#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
.venv/bin/python -m pip install -r requirements.txt
source scripts/postgres.sh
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
