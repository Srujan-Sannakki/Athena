"""Operator-owned production quotas; callers cannot raise them via workspace policy."""
import os
from datetime import datetime, timezone
from time import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS installation_daily_usage(
 day TEXT PRIMARY KEY, calls BIGINT NOT NULL, reserved BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS installation_daily_embeddings(day TEXT PRIMARY KEY, items BIGINT NOT NULL);
CREATE INDEX IF NOT EXISTS jobs_owner_created ON jobs(owner,created);
CREATE INDEX IF NOT EXISTS orchestration_owner_created ON orchestration_sessions(owner,created);
"""


class InstallationLimit(PermissionError):
    pass


class RunLimit(ValueError):
    pass


def configured(name, default, maximum):
    raw = os.getenv(name, str(default))
    if not raw.isascii() or not raw.isdigit() or len(raw) > 12 or int(raw) > maximum:
        raise RuntimeError("Invalid installation limit: " + name)
    return int(raw)


def production():
    return os.getenv("ATHENA_PRODUCTION") == "1"


def validate_configuration():
    if production():
        configured("ATHENA_DAILY_MODEL_CALLS", 200, 100000)
        configured("ATHENA_DAILY_RESERVED_PAISE", 0, 10**9)
        configured("ATHENA_WORKSPACE_RUNS", 100, 10000)
        configured("ATHENA_WORKSPACE_DAILY_PLANS", 30, 10000)
        configured("ATHENA_WORKSPACE_LIBRARY_ITEMS", 100, 10000)
        configured("ATHENA_RUN_COMMENTS", 200, 10000)
        configured("ATHENA_MAX_ACCOUNTS", 1000, 1000000)
        configured("ATHENA_DAILY_EMBEDDINGS", 2000, 1000000)


def check_new_run(c, owner):
    if not production():
        return
    n = c.execute("SELECT count(*) AS n FROM jobs WHERE owner=? AND expires>?", (owner,time())).fetchone()["n"]
    if n >= configured("ATHENA_WORKSPACE_RUNS", 100, 10000):
        raise RunLimit("Installation storage limit reached. Delete an old run or wait for expiry.")


def check_new_plan(c, owner):
    if not production():
        return
    n = c.execute("SELECT count(*) AS n FROM orchestration_sessions WHERE owner=? AND created>?", (owner,time()-86400)).fetchone()["n"]
    if n >= configured("ATHENA_WORKSPACE_DAILY_PLANS", 30, 10000):
        raise ValueError("Installation planning limit reached. Try again tomorrow.")


def reserve_model(c, reserved):
    """Count a dispatch before network I/O; never release it on account deletion.
    Called inside the serialized PostgreSQL state transaction. Reservations are
    intentionally conservative; provider invoices remain authoritative.
    """
    if not production():
        return
    day = datetime.now(timezone.utc).date().isoformat()
    calls = configured("ATHENA_DAILY_MODEL_CALLS", 200, 100000)
    money = configured("ATHENA_DAILY_RESERVED_PAISE", 0, 10**9)
    c.execute("INSERT INTO installation_daily_usage VALUES(?,0,0) ON CONFLICT DO NOTHING", (day,))
    updated = c.execute("""UPDATE installation_daily_usage SET calls=calls+1,reserved=reserved+?
                           WHERE day=? AND calls<? AND reserved+?<=?""", (reserved,day,calls,reserved,money))
    if not updated.rowcount:
        raise InstallationLimit("Installation daily model quota reached. Try again tomorrow.")


def check_library(c, owner, kind, name):
    if not production() or c.execute("SELECT 1 FROM library WHERE owner=? AND kind=? AND name=?", (owner,kind,name)).fetchone():
        return
    count = c.execute("SELECT count(*) AS n FROM library WHERE owner=?", (owner,)).fetchone()["n"]
    if count >= configured("ATHENA_WORKSPACE_LIBRARY_ITEMS", 100, 10000):
        raise RunLimit("Workspace library limit reached. Remove an old saved item first.")


def check_comment(c, job):
    if production() and c.execute("SELECT count(*) AS n FROM comments WHERE job=?", (job,)).fetchone()["n"] >= configured("ATHENA_RUN_COMMENTS", 200, 10000):
        raise RunLimit("Run comment limit reached.")


def registration_available(c):
    return not production() or c.execute("SELECT count(*) AS n FROM accounts").fetchone()["n"] < configured("ATHENA_MAX_ACCOUNTS", 1000, 1000000)


def reserve_embeddings(c, items):
    if not production():
        return True
    day = datetime.now(timezone.utc).date().isoformat()
    c.execute("INSERT INTO installation_daily_embeddings VALUES(?,0) ON CONFLICT DO NOTHING", (day,))
    return bool(c.execute("UPDATE installation_daily_embeddings SET items=items+? WHERE day=? AND items+?<=?",
                          (items,day,items,configured("ATHENA_DAILY_EMBEDDINGS",2000,1000000))).rowcount)
