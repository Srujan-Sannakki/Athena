#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
if ! .venv/bin/python -c 'import uvicorn,fastapi,httpx' 2>/dev/null; then
  .venv/bin/python -m pip install -r requirements.txt
fi
case "${1:-}" in
  --gemini)
    if [ -z "${GEMINI_API_KEY:-}" ]; then
      read -rs -p "Gemini free-tier API key (hidden): " GEMINI_API_KEY
      echo
      test -n "$GEMINI_API_KEY"
      export GEMINI_API_KEY
    fi ;;
  --offline) export ATHENA_OFFLINE=1 ;;
  "") ;;
  *) echo "Use --gemini or --offline"; exit 2 ;;
esac
exec .venv/bin/python -m uvicorn studio.local:app --host 127.0.0.1 --port "${ATHENA_STUDIO_PORT:-8010}"
