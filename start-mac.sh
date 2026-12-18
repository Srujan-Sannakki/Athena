#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
.venv/bin/python -m pip install -r requirements.txt
if [[ -z "${ATHENA_DATABASE_URL:-}" ]]; then
    if ! brew list --versions postgresql@17 >/dev/null; then
        brew install postgresql@17
    fi
    pg="$(brew --prefix postgresql@17)/bin"
    base="$PWD/.athena-pg"
    mkdir -p -m 700 "$base"
    if [[ ! -f "$base/data/PG_VERSION" ]]; then
        "$pg/initdb" -D "$base/data" --encoding=UTF8 --locale=C -A trust
    fi
    if ! "$pg/pg_ctl" -D "$base/data" status >/dev/null; then
        "$pg/pg_ctl" -D "$base/data" -l "$base/server.log" -o "-k '$base' -c listen_addresses='' -p 55432" -w start
        trap '"$pg/pg_ctl" -D "$base/data" -m fast -w stop' EXIT
    fi
    export PGHOST="$base" PGPORT=55432
    export ATHENA_DATABASE_URL="dbname=postgres"
fi
if [[ "${1:-}" == "--gemini" && -z "${GEMINI_API_KEY:-}" ]]; then
    read -r -s -p "Gemini API key from your free-tier project (hidden): " GEMINI_API_KEY
    echo
    if [[ -z "$GEMINI_API_KEY" ]]; then
        echo "Missing Gemini API key." >&2
        exit 1
    fi
    export GEMINI_API_KEY
fi
.venv/bin/python -m uvicorn backend:app --host 127.0.0.1 --port 8000
