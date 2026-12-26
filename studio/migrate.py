"""Read-only SQLite source migration and audit; SQLite is never a runtime store."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from time import time

from . import engine, storage
import runs

ROOT = Path(__file__).resolve().parents[1]
STUDIO_SOURCE = ROOT / ".athena-studio.sqlite3"
LEGACY_SOURCE = ROOT / ".athena.sqlite3"
# Login sessions, auth throttles and uncommitted proposals are intentionally
# not restored; their original bytes remain in the protected source backup.
TABLES = ("accounts","jobs","tasks","events","library","hooks","planning","comments","schedules","switches","memories","evaluations","corrections","policies","usage_log")
LEGACY_TABLES = ("runs","plans","requests","leases")
OPTIONAL = {"memories", "evaluations", "requests","corrections","policies","usage_log"}


def open_source(path):
    source = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    return source


def backup_source(path, destination=None):
    """Use SQLite's consistent backup API (also captures any committed WAL)."""
    path = Path(path)
    if destination is None:
        folder = ROOT / ".athena-backups" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        folder.mkdir(mode=0o700, parents=True)
        folder.parent.chmod(0o700)
        destination = folder / path.name
    destination = Path(destination)
    # Refuse to overwrite even an existing backup.
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with closing(open_source(path)) as src, closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup integrity check failed. Source has not been changed.")
    return destination


def source_columns(source, table):
    if not source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        if table not in OPTIONAL:
            raise RuntimeError(f"Missing required source table {table}. No data imported.")
        return None
    return [col["name"] for col in source.execute(f'PRAGMA table_info("{table}")')]


def row_digest(row, columns):
    """Fingerprint each field with type and length framing; do not retain large blobs."""
    digest = hashlib.sha256()
    for name in columns:
        value = row[name]
        if isinstance(value, (bytes, memoryview)):
            kind, body = b"bytes", bytes(value)
        elif value is None:
            kind, body = b"null", b""
        else:
            kind, body = type(value).__name__.encode(), str(value).encode("utf-8")
        digest.update(len(kind).to_bytes(4, "big"))
        digest.update(kind)
        digest.update(len(body).to_bytes(8, "big"))
        digest.update(body)
    return digest.digest()


def audit_rows(source, target, tables=TABLES):
    """Compare every source row by content; stream large artifacts, report counts only."""
    report = {}
    for table in tables:
        columns = source_columns(source, table)
        target_count = target.execute(f'SELECT count(*) AS n FROM "{table}"').fetchone()["n"]
        if columns is None:
            report[table] = dict(source=0, target=target_count, exact=0, changed=0, missing=0)
            continue
        names = ",".join(storage.quote_identifier(n) for n in columns)
        pk = [col["name"] for col in sorted(source.execute(f'PRAGMA table_info("{table}")'), key=lambda c: c["pk"]) if col["pk"]]
        old_counts, new_counts = Counter(), Counter()
        old_keys, new_keys = {}, set()
        for row in source.execute(f'SELECT {names} FROM "{table}"'):
            fingerprint = row_digest(row, columns)
            old_counts[fingerprint] += 1
            if pk:
                old_keys[fingerprint] = row_digest(row, pk)
        for row in target.execute(f'SELECT {names} FROM "{table}"'):
            new_counts[row_digest(row, columns)] += 1
            if pk:
                new_keys.add(row_digest(row, pk))
        exact = sum((old_counts & new_counts).values())
        changed = sum(n for fingerprint, n in (old_counts-new_counts).items()
                      if pk and old_keys[fingerprint] in new_keys)
        source_count = sum(old_counts.values())
        report[table] = dict(source=source_count, target=target_count, exact=exact,
                             changed=changed, missing=source_count-exact-changed)
    return report


def copy_rows(source, target, tables=TABLES):
    source.row_factory = sqlite3.Row
    if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or source.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("Source integrity or references are broken. No data imported.")
    for table in tables:
        if target.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone():
            raise RuntimeError("PostgreSQL already contains data. Refusing to merge workspaces.")
    if tables == TABLES and source.execute("SELECT 1 FROM jobs WHERE state IN ('ready','running','paused')").fetchone():
        raise RuntimeError("Finish or cancel active and paused Studio runs before migration.")
    if tables == LEGACY_TABLES and source.execute("SELECT 1 FROM leases WHERE expires_at>?", (time(),)).fetchone():
        raise RuntimeError("Stop legacy workers and wait for their leases to expire before migration.")
    counts = {}
    for table in tables:
        columns = source_columns(source, table)
        if columns is None:
            counts[table] = 0
            continue
        expected = target.execute(f'SELECT * FROM "{table}" LIMIT 0').description
        if columns != [col.name for col in expected if col.name != "vec"]:
            raise RuntimeError(f"Unexpected schema for {table}. No data imported.")
        names = ",".join(storage.quote_identifier(n) for n in columns)
        rows = source.execute(f'SELECT {names} FROM "{table}"')
        count = 0
        while batch := rows.fetchmany(50):
            target.executemany(f'INSERT INTO "{table}"({names}) VALUES ({",".join("?" for _ in columns)})',
                               [tuple(row) for row in batch])
            count += len(batch)
        counts[table] = count
    verified = audit_rows(source, target, tables)
    if any(row["exact"] != row["source"] or row["target"] != row["source"] for row in verified.values()):
        raise RuntimeError("Row-content verification failed. No data imported.")
    return counts


def migrate(path=STUDIO_SOURCE, *, legacy=False, verify_only=False):
    path = Path(path)
    tables = LEGACY_TABLES if legacy else TABLES
    db = runs.db if legacy else engine.db
    if not path.is_file():
        raise FileNotFoundError(path)
    if not verify_only:
        (runs.init if legacy else engine.init)()
    with db(read=verify_only) as target:
        imported = target.execute("SELECT 1 FROM imports WHERE source='sqlite'").fetchone()
        if verify_only or imported:
            with closing(open_source(path)) as source:
                source.execute("BEGIN")
                return {"status": "already_imported" if imported else "not_imported",
                        "tables": audit_rows(source, target, tables)}
        # Stop rather than merging a separate populated destination.
        for table in tables:
            if target.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone():
                raise RuntimeError("Destination contains data without an import receipt. Run --verify-only; no automatic merge.")
        backed_up = backup_source(path)
        with closing(open_source(backed_up)) as source:
            source.execute("BEGIN")
            counts = copy_rows(source, target, tables)
            verified = audit_rows(source, target, tables)
        if not legacy:
            target.execute("""SELECT setval(pg_get_serial_sequence('events','seq'),
                            COALESCE(max(seq),1), count(*)>0) FROM events""")
        target.execute("INSERT INTO imports(source) VALUES ('sqlite')")
        return {"status": "imported", "counts": counts, "tables": verified,
                "backup": str(backed_up), "sha256": hashlib.sha256(backed_up.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true", help="Compare without writing to PostgreSQL")
    parser.add_argument("--studio-source", type=Path, default=Path(os.getenv("ATHENA_STUDIO_DB", STUDIO_SOURCE)))
    parser.add_argument("--legacy-source", type=Path, default=LEGACY_SOURCE)
    args = parser.parse_args()
    reports = {}
    for label, path, legacy in (("studio", args.studio_source, False), ("legacy", args.legacy_source, True)):
        if path.exists():
            reports[label] = migrate(path, legacy=legacy, verify_only=args.verify_only)
        else:
            reports[label] = {"status": "no_source"}
    print(json.dumps(reports, indent=2))
    if args.verify_only and any(
        any(row["missing"] or row["changed"] for row in item.get("tables", {}).values())
        or item["status"] == "not_imported" for item in reports.values()
    ):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
