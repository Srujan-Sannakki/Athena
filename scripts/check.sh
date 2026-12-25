#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python="${PYTHON:-.venv/bin/python}"
if [[ ! -x "$python" ]]; then
    echo "Set up .venv first. See CONTRIBUTING.md." >&2
    exit 1
fi
temp="$(mktemp -d)"
trap 'rm -rf "$temp"' EXIT
unset ATHENA_DATABASE_URL
export ATHENA_STUDIO_DB="$temp/studio.sqlite3"
for file in start-*.sh scripts/*.sh; do bash -n "$file"; done
for file in web/*.js web/studio/*.js; do node --check "$file"; done
"$python" scripts/check_docs.py
"$python" -m unittest discover -s tests -t . -v
