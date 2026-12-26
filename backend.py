"""Single-user FastAPI and PostgreSQL service for the Athena dashboard."""

import asyncio
from contextlib import asynccontextmanager
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import psycopg
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from athena import MAX_INPUT_BYTES, read_rows
from core.planning import plan_totals, plan_with_model
from runs import POLICIES
from core.monitoring import monitor
from core import goals
from studio import api as studio_api, connect as studio_connect, storage
from core.research import repository, steps, DEFAULT
from core.web_sources import public_url
from core.workflows import MODES, REGISTRY, resolve_mode, run_workflow


ROOT = Path(__file__).resolve().parent
SCHEMA = """
CREATE TABLE IF NOT EXISTS athena_calls (
    id text PRIMARY KEY, started timestamptz DEFAULT clock_timestamp(), metrics jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS athena_calls_time ON athena_calls(started DESC);
CREATE TABLE IF NOT EXISTS athena_runs (
    id text PRIMARY KEY, input_name text NOT NULL, input_bytes bytea NOT NULL,
    input_sha256 text NOT NULL, specification text NOT NULL,
    request_key text UNIQUE, fingerprint text NOT NULL,
    created_at timestamptz DEFAULT now(), current_version integer DEFAULT 1,
    state text DEFAULT 'awaiting_approval', attempts integer DEFAULT 0,
    token text, expires_at timestamptz, outcome text
);
CREATE TABLE IF NOT EXISTS athena_plans (
    run_id text REFERENCES athena_runs(id), version integer,
    blank_policy text NOT NULL CHECK (blank_policy IN ('exclude','reject')),
    approved_at timestamptz, PRIMARY KEY(run_id, version)
);
"""


def connect():
    return psycopg.connect(storage.url(), row_factory=dict_row, connect_timeout=5)


def save_call(call):
    with connect() as db:
        db.execute("""
            INSERT INTO athena_calls(id, metrics) VALUES (%s, %s::jsonb)
            ON CONFLICT (id) DO UPDATE SET metrics=excluded.metrics
        """, (call["id"], json.dumps(call)))


def work_once():
    with connect() as db:
        row = db.execute("""
            UPDATE athena_runs SET state='running', attempts=attempts+1,
                token=%s, expires_at=clock_timestamp()+
                CASE WHEN specification::json->>'mode'='research' THEN interval '180 seconds'
                     ELSE interval '30 seconds' END
            WHERE id = (
                SELECT id FROM athena_runs WHERE state='approved'
                    OR (state='running' AND expires_at <= clock_timestamp())
                ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED
            ) RETURNING *
        """, (uuid4().hex,)).fetchone()
        if not row:
            return
        row["blank_policy"] = db.execute(
            "SELECT blank_policy FROM athena_plans WHERE run_id=%s AND version=%s AND approved_at IS NOT NULL",
            (row["id"], row["current_version"]),
        ).fetchone()["blank_policy"]
    if row["attempts"] > 1 and json.loads(row["specification"]).get("mode") == "research":
        state, outcome = "needs_review", {"failures": ["Research interrupted. Create a new run to retry."]}
    else:
        with monitor(row["id"], save_call):
            state, outcome = run_workflow(row)
    with connect() as db:
        db.execute("""
            UPDATE athena_runs SET state=%s, outcome=%s, token=NULL, expires_at=NULL
            WHERE id=%s AND state='running' AND token=%s AND expires_at > clock_timestamp()
        """, (state, json.dumps(outcome), row["id"], row["token"]))


async def watch():
    while True:
        try:
            await asyncio.to_thread(work_once)
        except psycopg.Error:
            await asyncio.sleep(3)
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app):
    with connect() as db:
        db.execute(SCHEMA)
    studio_api.e.init()
    workers = [asyncio.create_task(studio_api.worker()) for _ in range(3)]
    workers.append(asyncio.create_task(studio_api.memory_worker()))
    task = asyncio.create_task(watch())
    try:
        yield
    finally:
        task.cancel()
        for worker in workers:
            worker.cancel()
        await asyncio.gather(task, *workers, return_exceptions=True)


app = FastAPI(lifespan=lifespan)
app.include_router(studio_api.router)
app.include_router(studio_connect.router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


class Problem(Exception):
    def __init__(self, message, status=422):
        self.message = message
        self.status = status


@app.exception_handler(Problem)
async def problem_response(request, error):
    return JSONResponse({"error": error.message}, status_code=error.status)


@app.middleware("http")
async def local_writes(request, call_next):
    if request.method == "POST":
        origin = request.headers.get("origin")
        if request.headers.get("x-athena-request") != "1" or (
            origin and origin != str(request.base_url).rstrip("/")
        ):
            return JSONResponse({"error": "Use the local Athena interface."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def details(db, run_id):
    row = db.execute("""
        SELECT id, input_name, input_sha256, specification, state, current_version, attempts, outcome
        FROM athena_runs WHERE id=%s
    """, (run_id,)).fetchone()
    if not row:
        raise Problem("Unknown run.", 404)
    row["request"] = json.loads(row.pop("specification"))
    row["outcome"] = json.loads(row["outcome"]) if row["outcome"] else None
    row["plans"] = db.execute("""
        SELECT version, blank_policy, to_char(approved_at AT TIME ZONE 'UTC',
            'YYYY-MM-DD HH24:MI:SS') AS approved_at
        FROM athena_plans WHERE run_id=%s ORDER BY version
    """, (run_id,)).fetchall()
    return row


@app.get("/api/monitor")
def call_history():
    with connect() as db:
        rows = db.execute("""
            SELECT started, metrics, started < now() - interval '3 minutes' AS stale
            FROM athena_calls ORDER BY started DESC LIMIT 100
        """).fetchall()
    calls = []
    for row in rows:
        call = row["metrics"]
        if call["status"] == "running" and row["stale"]:
            call["status"] = "unknown"
        calls.append(dict(call, started=row["started"]))
    return calls


@app.get("/api/capabilities")
def capabilities():
    return {"modes": {"goal": "Goal", **MODES} if os.getenv("GEMINI_API_KEY") else MODES, "gemini": bool(os.getenv("GEMINI_API_KEY"))}


@app.get("/api/runs")
def history():
    with connect() as db:
        return db.execute("SELECT id,input_name,state FROM athena_runs ORDER BY created_at DESC LIMIT 25").fetchall()


@app.get("/api/runs/{run_id}")
def show(run_id: str):
    with connect() as db:
        return details(db, run_id)


def create(name, raw, goal, key, use_model, mode="auto", review=False, extended=False, dynamic=False):
    try:
        if mode == "research":
            if not use_model or not os.getenv("GEMINI_API_KEY"):
                raise ValueError("Start with --gemini and allow goal planning.")
            url = raw.decode()
            kind = "legacy"
            if dynamic:
                if not goal:
                    raise ValueError("Describe what you want to accomplish.")
                if url:
                    public_url(url)
                name = goal[:100]
            elif not url and extended:
                if not goal:
                    raise ValueError("Enter a search question or public URL.")
                kind, name = "web", goal[:100]
            else:
                try:
                    name = repository(url)
                    if extended:
                        kind = "github"
                except ValueError:
                    if not extended:
                        raise
                    kind, name = "page", public_url(url).hostname
            selected = mode
        else:
            selected = resolve_mode(mode, name, goal, use_model)
    except ValueError as error:
        raise Problem(str(error)) from error
    digest = sha256(raw).hexdigest()
    fingerprint = sha256(json.dumps([name, digest, goal, "review" if review else "gemini" if use_model else False] + (["goal"] if dynamic else ["extended"] if extended else [])).encode()).hexdigest()
    with connect() as db:
        if key:
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))
            previous = db.execute(
                "SELECT id,fingerprint FROM athena_runs WHERE request_key=%s", (key,),
            ).fetchone()
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise Problem("This key belongs to a different request.", 409)
                return details(db, previous["id"])
        run_id = uuid4().hex
        try:
            if dynamic:
                with monitor(run_id, save_call):
                    spec = goals.plan(goal, url)
            elif selected == "research":
                spec = {"kind": kind, "url": raw.decode(), "goal": goal or DEFAULT, "operation": "research"}
            elif selected == "document":
                if not raw.decode("utf-8-sig").strip() or b"\x00" in raw:
                    raise ValueError("Provide nonempty UTF-8 meeting notes.")
                spec = {"goal": goal or "Extract action items", "operation": "actions"}
            elif use_model:
                with monitor(run_id, save_call):
                    spec = plan_with_model(goal, raw, consent=use_model, review=review)
            elif goal:
                spec = plan_totals(goal, raw)
            else:
                read_rows(raw)
                spec = plan_totals("Sum amount by region", raw)
            if selected == "data":
                read_rows(raw, (spec["group_by"], spec["amount"]))
            spec["mode"] = selected
            if dynamic:
                raw = json.dumps(spec, sort_keys=True).encode()
                digest = sha256(raw).hexdigest()
            else:
                spec["tasks"] = [step["description"] for step in spec["graph"]] if "graph" in spec else (steps(kind) if selected == "research" else list(REGISTRY[selected]))
        except (ValueError, csv.Error) as error:
            raise Problem(str(error)) from error
        except RuntimeError as error:
            raise Problem(str(error), 503) from error
        db.execute("""
            INSERT INTO athena_runs(id,input_name,input_bytes,input_sha256,specification,request_key,fingerprint)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
        """, (run_id, name, raw, digest, json.dumps(spec), key, fingerprint))
        db.execute("INSERT INTO athena_plans(run_id,version,blank_policy) VALUES (%s,1,'exclude')", (run_id,))
        return JSONResponse(details(db, run_id), status_code=201)


@app.post("/api/research")
def create_research(request: Request, data: dict):
    key = request.headers.get("idempotency-key")
    url, goal = data.get("url", ""), data.get("goal", "")
    if not key or len(key) > 128 or not isinstance(url, str) or len(url) > 2048 or not isinstance(goal, str) or len(goal) > 4000:
        raise Problem("Check the repository URL, question and request key.")
    return create("", url.strip().encode(), goal.strip(), key, data.get("consent") is True, "research",
                  extended=data.get("extended") is True, dynamic=data.get("dynamic") is True)


@app.post("/api/runs/sample")
def sample():
    return create("sales.csv", (ROOT / "examples/sales.csv").read_bytes(), "", None, False)


@app.post("/api/runs")
async def upload(request: Request):
    headers = request.headers
    name = unquote(headers.get("x-athena-file", ""))
    goal = unquote(headers.get("x-athena-goal", ""))
    key = headers.get("idempotency-key")
    use_model = headers.get("x-athena-gemini") == "consent"
    review = use_model and headers.get("x-athena-review") == "consent"
    if headers.get("x-athena-mode") == "research":
        raise Problem("Use the research form.")
    if not name.lower().endswith((".csv", ".txt")) or "/" in name or "\\" in name or len(name) > 255:
        raise Problem("Choose a CSV or TXT file.")
    if (goal or use_model) and not (key and 1 <= len(key) <= 128):
        raise Problem("Include a request key.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_INPUT_BYTES:
            raise Problem("Maximum size is 5 MiB.", 413)
        data.extend(chunk)
    return await run_in_threadpool(create, name, bytes(data), goal, key, use_model, headers.get("x-athena-mode", "auto"), review)


@app.post("/api/runs/{run_id}/{operation}")
def review(run_id: str, operation: str, action: dict):
    if operation not in {"approve", "revise"} or type(action.get("version")) is not int:
        raise Problem("Expected a versioned approval or revision.")
    with connect() as db:
        row = db.execute(
            "SELECT state,current_version,specification FROM athena_runs WHERE id=%s FOR UPDATE", (run_id,),
        ).fetchone()
        if not row:
            raise Problem("Unknown run.", 404)
        version = action["version"]
        if row["state"] != "awaiting_approval" or row["current_version"] != version:
            raise Problem("Review the current plan before approving.", 409)
        if operation == "approve":
            db.execute("UPDATE athena_plans SET approved_at=now() WHERE run_id=%s AND version=%s", (run_id, version))
            db.execute("UPDATE athena_runs SET state='approved' WHERE id=%s", (run_id,))
        else:
            if json.loads(row["specification"]).get("mode") in ("document", "research"):
                raise Problem("This workflow has no CSV policy.")
            if action.get("blank_policy") not in POLICIES:
                raise Problem("Choose a valid blank policy.")
            db.execute("INSERT INTO athena_plans(run_id,version,blank_policy) VALUES (%s,%s,%s)",
                       (run_id, version + 1, action["blank_policy"]))
            db.execute("UPDATE athena_runs SET current_version=current_version+1 WHERE id=%s", (run_id,))
        return details(db, run_id)


app.mount("/", StaticFiles(directory=ROOT / "web", html=True))
