"""Release acceptance using synthetic tasks, the Studio API, real DB and worker.

Default checks require no API keys or external services. --cloud opts into synthetic provider calls.
--live adds real Ollama chat and embedding calls (no model downloads).
"""
import argparse
import csv
from decimal import Decimal
from io import BytesIO, StringIO
import os
import re
from time import monotonic
from urllib.parse import urlsplit
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient
from studio import engine, memory, models
from studio.local import app
from tests.test_storage import isolated_postgres


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def post(client, action, **data):
    response = client.post("/studio-api/" + action, json=data)
    require(response.is_success, f"{action}: HTTP {response.status_code} {response.text[:500]}")
    return response.json()


def get(client, path):
    response = client.get("/studio-api/" + path)
    require(response.is_success, f"{path}: HTTP {response.status_code} {response.text[:500]}")
    return response.json()


def run(client, *, provider="Local", **objective):
    started = monotonic()
    require(models.reservation(provider) == 0, "Worker QA only authorizes zero-reservation providers")
    job = post(client, "create", provider=provider, calls=8, seconds=300, money=0, **objective)
    ident = job["id"]
    require(job["state"] == "pending", "Run must begin pending approval")
    require(engine.claim() is None, "Worker attempted to claim unapproved work")
    tasks = job["estimate"]["tasks"]
    require(all(t.get("provider") == provider for t in tasks if t["external"]),
            "Unexpected external destination in QA plan")
    ticks = [i for i, t in enumerate(tasks) if t["external"]]
    post(client, "approve", id=ident, version=job["version"], external=ticks)
    for _ in range(80):
        if not engine.work():
            break
    done = get(client, f"jobs/{ident}")
    if done["state"] != "finished":
        # Only synthetic QA data is used in this runner. Retain bounded
        # diagnostics before the disposable database is removed.
        print(f"  Diagnostics: {objective['flow']} used {done['calls']} calls", flush=True)
        for i,t in enumerate(done["tasks"]):
            response = client.get(f"/studio-api/jobs/{ident}/tasks/{i}")
            if response.is_success:
                body=response.json().get("content")
                if isinstance(body,str):
                    print(f"  Task {i+1} checkpoint: {body[:1500]}",flush=True)
        for event in done.get("events",[]):
            if event["kind"] in ("correction","retry","failed","blocked"):
                print(f"  {event['kind']}: {event.get('info','')}",flush=True)
    require(done["state"] == "finished", f"{objective['flow']} run {done['state']}: " +
            "; ".join(str(t.get("error") or t.get("check")) for t in done["tasks"] if t["state"] != "done"))
    require(done["spent"] == 0, "Offline task unexpectedly spent money")
    response = client.get(f"/studio-api/jobs/{ident}/download")
    require(response.is_success, f"Download returned HTTP {response.status_code}")
    with ZipFile(BytesIO(response.content)) as archive:
        files = {name.rsplit("/", 1)[-1]: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
    print(f"  {objective['flow']}: {done['state']} in {monotonic()-started:.2f}s, {done['calls']} model calls", flush=True)
    return done, files


def deterministic(client):
    sales, files = run(client, name="Regional revenue audit", flow="data", unit="INR", group="Region", amount="Amount",
                   goal="Calculate regional sales totals, exclude blank amounts and flag unusual records.",
                   source="Region,Amount\nWest,1250.50\nEast,800.00\nWest,249.50\nSouth,500.25\nEast,\nSouth,49.75\nWest,-50.00\n")
    rows = list(csv.DictReader(StringIO(files["totals.csv"].decode())))
    totals = {r["Region"]: Decimal(r["INR"]) for r in rows}
    require(totals == {"West":Decimal("1450"),"East":Decimal("800"),"South":Decimal("550")}, f"Incorrect totals: {totals}")
    require("2800.00" in files["summary.md"].decode().replace(",", ""), "Incorrect grand total")
    require("analysis.xlsx" in files, "Verified export lacks spreadsheet")
    _, files = run(client, name="Release meeting actions", flow="notes",
                   goal="Identify action owners and deadlines with original source references.",
                   source="Release meeting\nTODO: owner: Priya; due: 2026-03-12; prepare release notes.\nAction: owner: Arun; due: 2026-03-14; verify rollback plan.\nDiscussion: the project remains on track.")
    actions = files["actions.md"].decode()
    for fact in ("Priya","Arun","2026-03-12","2026-03-14","Source line 2","Source line 3"):
        require(fact in actions, f"Action deliverable missing {fact}")
    other = TestClient(app, headers={"X-Athena-Request":"1"})
    try:
        post(other, "auth/register", email="unrelated@example.invalid", password="unrelated-test-only")
        require(other.get(f"/studio-api/jobs/{sales['id']}").status_code==404, "Cross-workspace run access was not denied")
        require(other.get(f"/studio-api/jobs/{sales['id']}/download").status_code==404, "Cross-workspace export access was not denied")
    finally:
        other.close()
    print("PASS: exact decimal totals, spreadsheet export, source citations and account isolation", flush=True)


def live_preflight():
    """Differentiate missing server/models from an actual acceptance failure."""
    endpoint = urlsplit(models.OLLAMA)
    if (endpoint.hostname not in ("127.0.0.1","localhost","::1") or endpoint.scheme != "http"
            or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment):
        raise SystemExit("BLOCKED: live QA permits loopback Ollama only.")
    required = (models.MODELS["Local"], models.embedder())
    if any(models.cloud_alias(name) for name in required):
        raise SystemExit("BLOCKED: live QA requires locally installed, non-cloud models.")
    try:
        response = httpx.get(models.OLLAMA+"/api/tags",timeout=3,trust_env=False)
        response.raise_for_status()
        installed = {entry["name"] for entry in response.json()["models"]}
    except (httpx.HTTPError,ValueError,KeyError,TypeError):
        raise SystemExit("BLOCKED: Ollama API is unavailable. Install/start Ollama, then run the live QA again.") from None
    def tag(name):
        return name if ":" in name.rsplit("/",1)[-1] else name+":latest"
    missing = [name for name in required if tag(name) not in {tag(model) for model in installed}]
    if missing:
        raise SystemExit("BLOCKED: required local models are not installed: "+", ".join(missing)+
                         ". Pull them with ollama pull, then run live QA again.")


def live_document(client, provider="Local"):
    print(f"Live model: {models.MODELS[provider]}", flush=True)
    # Short real tasks backed by supplied synthetic facts; verify the answer rather than
    # allowing the source appendix to satisfy the assertion.
    _, files = run(client, provider=provider, name="Inventory policy brief", flow="document",
                   goal="Summarize the reorder threshold and supplier lead time. Use the exact two numeric values, cite the source passage, and do not invent facts.",
                   source="Warehouse procedure. Reorder inventory when stock reaches 18 units. Standard supplier lead time is 42 days.")
    answer = files["analysis.md"].decode().split("\n\n## Sources", 1)[0]
    require(re.search(r"\b18\b", answer) and re.search(r"\b42\b", answer) and re.search(r"\[\d+\]", answer),
            "Document answer did not contain both facts and a citation")
    print("PASS: live document analysis and citations", flush=True)


def live_writing(client, provider="Local"):
    done, files = run(client, provider=provider, name="Service status notice", flow="writing", verify=True, corrections=2,
                      checks=["Friday","14:00","16:00","UTC"],
                      goal="Write a concise staff notice. The service is unavailable on Friday from 14:00 UTC to 16:00 UTC. Include Friday, both exact times and the UTC time zone, advise staff to save their work before the outage, and do not add unsupported facts.")
    notice = files["draft.md"].decode()
    require(all(x in notice for x in ("Friday","14:00","16:00","UTC")) and "sav" in notice.lower(), "Notice omitted required facts")
    require("review.md" in files, "Independent review stage missing")
    require(done["ledger"]["calls"] >= 2, "Usage ledger did not record writer and reviewer")
    print("PASS: live writing, review, and model usage", flush=True)


def live_procurement(client, provider="Local"):
    """A multi-agent decision memo with explicit source constraints and reviewer."""
    required=["North","South","14","28","21","150"]
    done,files=run(client,provider=provider,name="Supplier selection brief",flow="document",verify=True,corrections=2,checks=required,
                   goal="Write a procurement decision memo comparing both suppliers against the certification and delivery rules. State North and South, each lead time, the exact order quantity and deadline. Recommend North only if it meets the supplied criteria. Cite the source and do not invent facts.",
                   source="Supplier North: unit price INR 120, minimum order 100 units, lead time 14 days, certified.\nSupplier South: unit price INR 105, minimum order 300 units, lead time 28 days, certification pending.\nProcurement policy: select only certified suppliers. Order quantity is 150 units and delivery deadline is 21 days.")
    answer=files["analysis.md"].decode().split("\n\n## Sources",1)[0]
    require(all(re.search(r"\b"+re.escape(value)+r"\b",answer) for value in required),"Procurement answer omitted key source facts")
    require(re.search(r"\[\d+\]",answer) is not None,"Procurement memo lacks a citation")
    require("review.md" in files and done["ledger"]["calls"]>=2,"Procurement reviewer/accounting absent")
    print("PASS: multi-agent procurement memo with source fragments, citations and review (human decision review still needed)",flush=True)


def live_memory(client):
    require(not models.cloud_alias(models.embedder()), "Embedding model must be local")
    note = post(client, "memory_save", title="Incident runbook", text="Retain incident logs for ninety days to support postmortems.", private=True)
    post(client, "memory_save", title="Kitchen supplies", text="Purchase coffee filters and dishwashing liquid.")
    require(memory.index_pending() >= 2, f"Embedding model {models.embedder()} unavailable or failed to index")
    result = post(client, "memory_search", query="incident logs retention postmortems")
    require(result["mode"] == "semantic and keyword", "pgvector semantic retrieval was not used")
    match = next((r for r in result["results"] if r["id"] == note["id"]), None)
    require(match and match["similarity"] is not None and match["private"], "Expected private memory was not semantically retrieved")
    print(f"PASS: real embeddings ({models.embedder()}) + pgvector cosine similarity", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--complex", action="store_true", help="Add a multi-agent sourced procurement objective to live QA.")
    parser.add_argument("--cloud", nargs="+", choices=list(models.KEYS),
                        help="Opt into three synthetic worker objectives per explicitly free-tier provider.")
    args = parser.parse_args()
    if args.cloud:
        if args.live or len(set(args.cloud)) != len(args.cloud):
            parser.error("Use distinct cloud providers separately from local --live.")
        if os.getenv("ATHENA_PRODUCTION") == "1" or os.getenv("ATHENA_SMTP_HOST"):
            parser.error("Use a disposable QA environment without production or SMTP settings.")
        for name in args.cloud:
            if name not in models.available() or models.reservation(name) != 0:
                parser.error(f"{name} unavailable or not explicitly configured as free tier.")
    if not os.environ.get("ATHENA_TEST_DATABASE_URL"):
        parser.error("Run through scripts/qa-local.sh with a disposable PostgreSQL database.")
    os.environ["ATHENA_OFFLINE"] = "1"
    os.environ.pop("ATHENA_SANDBOX",None)
    with isolated_postgres():
        engine.init()
        # Explicit worker dispatch removes scheduling races and verifies the
        # same database/HTTP/worker code paths without background threads.
        client = TestClient(app, headers={"X-Athena-Request":"1"})
        try:
            require(client.get("/healthz").is_success, "Studio readiness failed")
            post(client,"auth/register",email="acceptance@example.invalid",password="acceptance-test-only")
            deterministic(client)
            if args.cloud:
                os.environ["ATHENA_OFFLINE"] = "0"
                failures = []
                for provider in args.cloud:
                    for case in (live_document, live_writing, live_procurement):
                        try:
                            case(client, provider)
                        except AssertionError:
                            failures.append(f"{provider} {case.__name__}")
                if failures:
                    raise SystemExit("Cloud worker checks failed: " + ", ".join(failures))
            if args.live:
                live_preflight()
                failures=[]
                checks=(live_document, live_writing, live_memory)+( (live_procurement,) if args.complex else () )
                for check in checks:
                    try:
                        check(client)
                    except AssertionError as exc:
                        failures.append(check.__name__+": "+str(exc))
                        print("FAIL: "+failures[-1],flush=True)
                if failures:
                    raise SystemExit("Live acceptance failed: "+"; ".join(failures))
        finally:
            client.close()
    print("Acceptance smoke tests passed.", flush=True)


if __name__ == "__main__":
    main()
