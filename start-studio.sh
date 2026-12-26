#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${1:-}" == "--configure-auth" ]]; then
  exec python3 scripts/configure_auth.py
fi
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
if ! .venv/bin/python -c 'import uvicorn,fastapi,httpx,psycopg,pypdf' 2>/dev/null; then
  .venv/bin/python -m pip install -r requirements.txt
fi
for option in "$@"; do
case "$option" in
  --gemini)
    if [ -z "${GEMINI_API_KEY:-}" ]; then
      read -rs -p "Gemini API key (hidden): " GEMINI_API_KEY
      echo
      test -n "$GEMINI_API_KEY"
      export GEMINI_API_KEY
    fi
    if [[ "${ATHENA_GEMINI_FREE_TIER:-}" != 1 && ( -z "${ATHENA_GEMINI_RESERVE_PAISE:-}" || "${ATHENA_GEMINI_RESERVE_PAISE:-}" == 0 ) ]]; then
      if read -r -p "Confirm your Gemini project uses the free tier (y/N): " confirmation && [[ "$confirmation" == [yY] ]]; then
        export ATHENA_GEMINI_FREE_TIER=1
      else
        echo "Gemini cost unknown. Set ATHENA_GEMINI_RESERVE_PAISE or explicitly confirm free tier before model calls."
      fi
    fi ;;
  --offline) export ATHENA_OFFLINE=1 ;;
  *) echo "Use --gemini, --offline or --configure-auth"; exit 2 ;;
esac
done
source scripts/postgres.sh
echo "Studio storage: PostgreSQL + pgvector"
.venv/bin/python scripts/configure_auth.py --run .venv/bin/python -m uvicorn studio.local:app --host 127.0.0.1 --port "${ATHENA_STUDIO_PORT:-8010}"
