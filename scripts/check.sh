#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python="${PYTHON:-.venv/bin/python}"
if [[ ! -x "$python" ]]; then
    echo "Set up .venv first. See CONTRIBUTING.md." >&2
    exit 1
fi
for file in start-*.sh scripts/*.sh deploy/*.sh; do bash -n "$file"; done
for file in web/*.js web/studio/*.js; do node --check "$file"; done
"$python" scripts/check_docs.py
"$python" -c 'import json; [json.load(open(p)) for p in (".claude-plugin/marketplace.json","integrations/athena/.claude-plugin/plugin.json")]'
if [[ "${1:-}" == "--unit-only" ]]; then
    unset ATHENA_DATABASE_URL ATHENA_TEST_DATABASE_URL
    echo "Unit-only checks: PostgreSQL integration tests will be skipped."
else
    if [[ -z "${ATHENA_TEST_DATABASE_URL:-}" ]]; then
        echo "Full checks require ATHENA_TEST_DATABASE_URL (disposable PostgreSQL + pgvector database)." >&2
        echo "Use --unit-only for explicitly limited checks." >&2
        exit 2
    fi
    # Preflight prevents a misleading success when PostgreSQL is unreachable.
    "$python" - <<'PY'
import os, psycopg
with psycopg.connect(os.environ["ATHENA_TEST_DATABASE_URL"], connect_timeout=5) as db:
    if not db.execute("SELECT 1 FROM pg_available_extensions WHERE name='vector'").fetchone():
        raise SystemExit("Test database must provide pgvector.")
print("PostgreSQL + pgvector preflight passed.")
PY
fi
"$python" -m unittest discover -s tests -t . -v
