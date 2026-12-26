#!/usr/bin/env bash
# Compare actual SQLite sources to an explicitly specified running PostgreSQL.
# No initialization, import, deletion or backup writes are performed.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -z "${ATHENA_DATABASE_URL:-}" ]]; then
    echo "Set ATHENA_DATABASE_URL to the existing migrated database before running. For the private local cluster:" >&2
    echo 'ATHENA_DATABASE_URL="dbname=postgres host=$PWD/.athena-pg port=55432" bash scripts/verify-migration.sh' >&2
    exit 2
fi
.venv/bin/python -m studio.migrate --verify-only
