"""Save, approve, and execute versioned CSV runs in a local database."""

import argparse
from contextlib import closing
import csv
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import time
from uuid import uuid4

from core.planning import plan_totals
from athena import calculate, format_amount, read_input, read_rows, verify


POLICIES = ("exclude", "reject")
DB_CLOCK = "(julianday('now') - 2440587.5) * 86400.0"
DEFAULT_LEASE_SECONDS = 30
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    input_name TEXT NOT NULL,
    input_bytes BLOB NOT NULL,
    input_sha256 TEXT NOT NULL,
    current_version INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('awaiting_approval', 'approved', 'verified', 'needs_review')),
    outcome TEXT
);
CREATE TABLE IF NOT EXISTS plans (
    run_id TEXT NOT NULL REFERENCES runs(id),
    version INTEGER NOT NULL,
    blank_policy TEXT NOT NULL CHECK (blank_policy IN ('exclude', 'reject')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    approved_at TEXT,
    PRIMARY KEY (run_id, version)
);
CREATE TABLE IF NOT EXISTS requests (
    run_id TEXT PRIMARY KEY REFERENCES runs(id),
    request_key TEXT NOT NULL UNIQUE,
    specification TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS leases (
    run_id TEXT PRIMARY KEY REFERENCES runs(id),
    token TEXT NOT NULL,
    expires_at REAL NOT NULL,
    attempts INTEGER NOT NULL
);
"""


def submit(connection, path: Path) -> str:
    return submit_bytes(connection, path.name, read_input(path))


def submit_bytes(connection, name: str, raw: bytes, goal=None, request_key=None) -> str:
    if goal is None:
        read_rows(raw)
    else:
        spec = plan_totals(goal, raw)
        read_rows(raw, (spec["group_by"], spec["amount"]))
    run_id = uuid4().hex
    connection.execute(
        """INSERT INTO runs (id, input_name, input_bytes, input_sha256, current_version, state)
           VALUES (?, ?, ?, ?, 1, 'awaiting_approval')""",
        (run_id, name, raw, sha256(raw).hexdigest()),
    )
    connection.execute(
        "INSERT INTO plans (run_id, version, blank_policy) VALUES (?, 1, 'exclude')",
        (run_id,),
    )
    if goal is not None:
        connection.execute(
            "INSERT INTO requests VALUES (?, ?, ?)", (run_id, request_key, json.dumps(spec)),
        )
    return run_id


def require_current_review(run: sqlite3.Row, version: int) -> None:
    if version != run["current_version"]:
        raise ValueError(f"Plan {version} is stale. Current version: {run['current_version']}.")
    if run["state"] != "awaiting_approval":
        raise ValueError(f"The run is already {run['state']}.")


def revise(connection, run: sqlite3.Row, version: int, blank_policy: str) -> None:
    require_current_review(run, version)
    connection.execute(
        "INSERT INTO plans (run_id, version, blank_policy) VALUES (?, ?, ?)",
        (run["id"], version + 1, blank_policy),
    )
    connection.execute("UPDATE runs SET current_version = ? WHERE id = ?", (version + 1, run["id"]))


def approve(connection, run: sqlite3.Row, version: int) -> None:
    require_current_review(run, version)
    connection.execute(
        """UPDATE plans SET approved_at = CURRENT_TIMESTAMP
           WHERE run_id = ? AND version = ?""",
        (run["id"], version),
    )
    connection.execute("UPDATE runs SET state = 'approved' WHERE id = ?", (run["id"],))


def claim(connection, run_id: str | None, lease_seconds: int) -> sqlite3.Row | None:
    token = uuid4().hex
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        candidate = connection.execute(
            f"""SELECT r.id FROM runs r
                JOIN plans p ON p.run_id = r.id AND p.version = r.current_version
                LEFT JOIN leases l ON l.run_id = r.id
                WHERE r.state = 'approved' AND p.approved_at IS NOT NULL
                  AND (? IS NULL OR r.id = ?)
                  AND (l.run_id IS NULL OR l.expires_at <= {DB_CLOCK})
                ORDER BY p.approved_at, r.id LIMIT 1""",
            (run_id, run_id),
        ).fetchone()
        if candidate is None:
            return None
        connection.execute(
            f"""INSERT INTO leases (run_id, token, expires_at, attempts)
                VALUES (?, ?, {DB_CLOCK} + ?, 1)
                ON CONFLICT (run_id) DO UPDATE SET token = excluded.token,
                    expires_at = excluded.expires_at, attempts = leases.attempts + 1""",
            (candidate["id"], token, lease_seconds),
        )
        return connection.execute(
            """SELECT r.*, p.blank_policy, l.token, l.attempts, q.specification
               FROM runs r JOIN plans p ON p.run_id = r.id AND p.version = r.current_version
               JOIN leases l ON l.run_id = r.id LEFT JOIN requests q ON q.run_id = r.id WHERE r.id = ?""",
            (candidate["id"],),
        ).fetchone()


def evaluate(run: sqlite3.Row) -> tuple[str, dict]:
    raw = run["input_bytes"]
    if sha256(raw).hexdigest() != run["input_sha256"]:
        return "needs_review", {"failures": ["The saved input failed its integrity check."]}

    spec = json.loads(run["specification"]) if run["specification"] else None
    columns = (spec["group_by"], spec["amount"]) if spec else None
    rows = read_rows(raw, columns)
    if run["blank_policy"] == "reject" and any(not amount for _, amount in rows):
        return "needs_review", {"failures": ["The approved plan rejects rows with blank amounts."]}

    result = calculate(rows)
    failures = verify(raw, result, columns)
    if failures:
        return "needs_review", {"failures": failures}
    return "verified", {
        "totals": [
            {"region": region, "total": format_amount(cents)}
            for region, cents in result.totals
        ],
        "included": result.included,
        "excluded": result.excluded,
    }


def publish(connection, run: sqlite3.Row, state: str, outcome: dict) -> bool:
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        accepted = connection.execute(
            f"""UPDATE runs SET state = ?, outcome = ?
                WHERE id = ? AND current_version = ? AND state = 'approved'
                  AND EXISTS (
                    SELECT 1 FROM leases
                    WHERE run_id = runs.id AND token = ? AND expires_at > {DB_CLOCK}
                  )""",
            (state, json.dumps(outcome), run["id"], run["current_version"], run["token"]),
        )
        return accepted.rowcount == 1


def describe(connection, run_id: str) -> dict:
    run = connection.execute(
        "SELECT id, input_name, input_sha256, current_version, state, outcome FROM runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    details = dict(run)
    request = connection.execute("SELECT specification FROM requests WHERE run_id = ?", (run_id,)).fetchone()
    if request:
        details["request"] = json.loads(request["specification"])
    details["outcome"] = json.loads(run["outcome"]) if run["outcome"] else None
    lease = connection.execute(
        f"SELECT attempts, expires_at > {DB_CLOCK} AS active FROM leases WHERE run_id = ?",
        (run_id,),
    ).fetchone()
    details["attempts"] = lease["attempts"] if lease else 0
    if run["state"] == "approved" and lease is not None:
        details["state"] = "running" if lease["active"] else "ready_to_retry"
    details["plans"] = [
        dict(plan)
        for plan in connection.execute(
            """SELECT version, blank_policy, created_at, approved_at FROM plans
               WHERE run_id = ? ORDER BY version""",
            (run_id,),
        )
    ]
    return details


def main() -> int:
    parser = argparse.ArgumentParser(description="Save and review Athena runs across terminal sessions.")
    parser.add_argument("--db", type=Path, default=Path(".athena.sqlite3"), help="local run database")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("submit", help="save a CSV and propose plan version 1").add_argument(
        "input", type=Path,
    )
    commands.add_parser("show", help="display the plan history and outcome").add_argument("run_id")
    edit = commands.add_parser("revise", help="propose a new version with a different policy")
    edit.add_argument("run_id")
    edit.add_argument("version", type=int, help="current plan version")
    edit.add_argument("--blanks", required=True, choices=POLICIES, help="how to handle blank amounts")
    approval = commands.add_parser("approve", help="approve one specific plan version")
    approval.add_argument("run_id")
    approval.add_argument("version", type=int)
    commands.add_parser("execute", help="run the saved plan after approval").add_argument("run_id")
    worker = commands.add_parser("worker", help="claim and process one available approved run")
    worker.add_argument("--watch", action="store_true", help="keep polling for approved runs")
    worker.add_argument(
        "--lease-seconds", type=int, default=DEFAULT_LEASE_SECONDS,
        help="how long the worker's claim lasts (default: 30 seconds)",
    )
    args = parser.parse_args()
    if args.command == "worker" and args.lease_seconds <= 0:
        worker.error("--lease-seconds must be positive")

    try:
        with closing(sqlite3.connect(args.db)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.executescript(SCHEMA)
            if args.command in {"execute", "worker"}:
                run_id = args.run_id if args.command == "execute" else None
                lease_seconds = args.lease_seconds if args.command == "worker" else DEFAULT_LEASE_SECONDS
                if args.command == "worker" and args.watch:
                    while True:
                        pending = claim(connection, None, lease_seconds)
                        if pending is None:
                            time.sleep(0.5)
                            continue
                        state, outcome = evaluate(pending)
                        accepted = publish(connection, pending, state, outcome)
                        print(f"{pending['id']}: {state if accepted else 'claim expired'}", flush=True)
                run = claim(connection, run_id, lease_seconds)
                if run is None:
                    if run_id is not None:
                        raise ValueError("This run has no available approved work. Use show to inspect it.")
                    print("No approved work is ready.")
                    return 0
                run_id = run["id"]
                state, outcome = evaluate(run)
                if not publish(connection, run, state, outcome):
                    raise ValueError("The worker lost its claim before publishing. Use show to inspect the run.")
                with connection:
                    connection.execute("BEGIN")
                    details = describe(connection, run_id)
            else:
                with connection:
                    # Serialize review actions so revising and approving cannot race.
                    connection.execute("BEGIN" if args.command == "show" else "BEGIN IMMEDIATE")
                    if args.command == "submit":
                        run_id = submit(connection, args.input)
                    else:
                        run_id = args.run_id
                        run = connection.execute(
                            "SELECT id, current_version, state FROM runs WHERE id = ?", (run_id,),
                        ).fetchone()
                        if run is None:
                            raise ValueError(f"Unknown run: {run_id}.")
                        if args.command == "revise":
                            revise(connection, run, args.version, args.blanks)
                        elif args.command == "approve":
                            approve(connection, run, args.version)
                    details = describe(connection, run_id)
    except (OSError, ValueError, csv.Error, sqlite3.Error) as error:
        print(f"Athena: {error}", file=sys.stderr)
        return 1

    print(json.dumps(details, indent=2))
    return 2 if args.command in {"worker", "execute"} and details["state"] == "needs_review" else 0


if __name__ == "__main__":
    raise SystemExit(main())
