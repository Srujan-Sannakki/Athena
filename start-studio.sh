#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
if ! .venv/bin/python -c 'import uvicorn,fastapi,httpx,psycopg' 2>/dev/null; then
  .venv/bin/python -m pip install -r requirements.txt
fi
sqlite=0
for option in "$@"; do
case "$option" in
  --gemini)
    if [ -z "${GEMINI_API_KEY:-}" ]; then
      read -rs -p "Gemini free-tier API key (hidden): " GEMINI_API_KEY
      echo
      test -n "$GEMINI_API_KEY"
      export GEMINI_API_KEY
    fi ;;
  --offline) export ATHENA_OFFLINE=1 ;;
  --sqlite) sqlite=1 ;;
  *) echo "Use --gemini or --offline and optional --sqlite"; exit 2 ;;
esac
done
if [[ "$sqlite" == 1 ]]; then
    unset ATHENA_DATABASE_URL
    echo "Studio storage: SQLite"
else
    source scripts/postgres.sh
    echo "Studio storage: PostgreSQL"
fi
.venv/bin/python -m uvicorn studio.local:app --host 127.0.0.1 --port "${ATHENA_STUDIO_PORT:-8010}"
