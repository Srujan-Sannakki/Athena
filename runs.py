"""Save, approve, and execute versioned CSV runs in a local database."""

import argparse
from contextlib import closing
import csv
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4

from athena import calculate, format_amount, read_input, read_rows, verify


POLICIES = ("exclude", "reject")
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
"""


def submit(connection, path: Path) -> str:
    raw = read_input(path)
    read_rows(raw)
    run_id = uuid4().hex
    connection.execute(
        """INSERT INTO runs (id, input_name, input_bytes, input_sha256, current_version, state)
           VALUES (?, ?, ?, ?, 1, 'awaiting_approval')""",
        (run_id, path.name, raw, sha256(raw).hexdigest()),
    )
    connection.execute(
        "INSERT INTO plans (run_id, version, blank_policy) VALUES (?, 1, 'exclude')",
        (run_id,),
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


def execute(connection, run: sqlite3.Row) -> None:
    if run["state"] != "approved":
        raise ValueError("Only an approved run can be executed. Use show to view any saved result.")
    plan = connection.execute(
        "SELECT * FROM plans WHERE run_id = ? AND version = ?",
        (run["id"], run["current_version"]),
    ).fetchone()
    raw = run["input_bytes"]
    if plan["approved_at"] is None or sha256(raw).hexdigest() != run["input_sha256"]:
        raise ValueError("The saved approval or input failed its integrity check.")

    rows = read_rows(raw)
    if plan["blank_policy"] == "reject" and any(not amount for _, amount in rows):
        outcome = {"failures": ["The approved plan rejects rows with blank amounts."]}
        state = "needs_review"
    else:
        result = calculate(rows)
        failures = verify(raw, result)
        if failures:
            outcome = {"failures": failures}
            state = "needs_review"
        else:
            outcome = {
                "totals": [
                    {"region": region, "total": format_amount(cents)}
                    for region, cents in result.totals
                ],
                "included": result.included,
                "excluded": result.excluded,
            }
            state = "verified"

    connection.execute(
        "UPDATE runs SET state = ?, outcome = ? WHERE id = ?",
        (state, json.dumps(outcome), run["id"]),
    )


def describe(connection, run_id: str) -> dict:
    run = connection.execute(
        "SELECT id, input_name, input_sha256, current_version, state, outcome FROM runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    details = dict(run)
    details["outcome"] = json.loads(run["outcome"]) if run["outcome"] else None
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
    args = parser.parse_args()

    try:
        with closing(sqlite3.connect(args.db)) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.executescript(SCHEMA)
            # Serialize local writes so revising and approving cannot race.
            connection.execute("BEGIN" if args.command == "show" else "BEGIN IMMEDIATE")
            if args.command == "submit":
                run_id = submit(connection, args.input)
            else:
                run_id = args.run_id
                run = connection.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
                if run is None:
                    raise ValueError(f"Unknown run: {run_id}.")
                if args.command == "revise":
                    revise(connection, run, args.version, args.blanks)
                elif args.command == "approve":
                    approve(connection, run, args.version)
                elif args.command == "execute":
                    execute(connection, run)

            details = describe(connection, run_id)
    except (OSError, ValueError, csv.Error, sqlite3.Error) as error:
        print(f"Athena: {error}", file=sys.stderr)
        return 1

    print(json.dumps(details, indent=2))
    return 2 if args.command == "execute" and details["state"] == "needs_review" else 0


if __name__ == "__main__":
    raise SystemExit(main())
