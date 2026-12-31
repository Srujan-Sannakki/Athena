#!/usr/bin/env bash
# Release-gate test runner. Creates a separate temporary PostgreSQL cluster;
# never connects to the application's database or changes its SQLite backups.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mode=""
extended=0
cloud=""
for arg in "$@"; do
    case "$arg" in
        --live) mode="--live" ;;
        --extended) extended=1 ;;
        --cloud=Gemini|--cloud=OpenAI|--cloud=Claude) cloud="${arg#--cloud=}" ;;
        *) echo "Usage: bash scripts/qa-local.sh [--live | --cloud=Gemini|OpenAI|Claude] [--extended]" >&2; exit 2 ;;
    esac
done
if [[ -n "$cloud" && -n "$mode" ]]; then
    echo "Run local and cloud QA separately." >&2
    exit 2
fi
# Keep the selected credential out of the integration-test environment.
# xtrace can disclose secrets; disable it before any credential expansion.
set +x
qa_key=""
qa_confirmed=""
if [[ -n "$cloud" ]]; then
    case "$cloud" in
        Gemini) key_name=GEMINI_API_KEY; free_name=ATHENA_GEMINI_FREE_TIER ;;
        OpenAI) key_name=OPENAI_API_KEY; free_name=ATHENA_OPENAI_FREE_TIER ;;
        Claude) key_name=ANTHROPIC_API_KEY; free_name=ATHENA_CLAUDE_FREE_TIER ;;
    esac
    qa_key="${!key_name:-}"
    qa_confirmed="${!free_name:-}"
fi
if [[ ! -x .venv/bin/python ]]; then
    echo "Create Athena's .venv and install requirements first." >&2
    exit 2
fi
pg="${ATHENA_QA_PG_BIN:-$(brew --prefix postgresql@17)/bin}"
for executable in initdb pg_ctl psql createdb; do
    [[ -x "$pg/$executable" ]] || { echo "Missing $pg/$executable" >&2; exit 2; }
done
mkdir -p .athena-qa
report="$PWD/.athena-qa/$(date +%Y%m%d-%H%M%S)-$$.log"
temp="$(mktemp -d /tmp/athena-qa.XXXXXX)"
cleanup() {
    if "$pg/pg_ctl" -D "$temp/data" status >/dev/null 2>&1; then
        if ! "$pg/pg_ctl" -D "$temp/data" -m fast -w stop >/dev/null 2>&1; then
            echo "Could not stop temporary PostgreSQL; retaining $temp for inspection." >&2
            return
        fi
    fi
    rm -rf -- "$temp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
run_qa() {
echo "Athena QA report: $report"
echo "Creating a disposable PostgreSQL cluster; existing databases are untouched."
"$pg/initdb" -D "$temp/data" --encoding=UTF8 --locale=C -A trust >/dev/null
"$pg/pg_ctl" -D "$temp/data" -l "$temp/startup.log" -o "-k '$temp' -c listen_addresses='' -p 55433" -w start || {
    cat "$temp/startup.log" 2>/dev/null || true
    exit 1
}
# Do not inherit PG connection/service settings or production DSNs.
unset PGHOSTADDR PGSERVICE PGSERVICEFILE PGDATABASE PGUSER PGPASSWORD PGOPTIONS ATHENA_DATABASE_URL ATHENA_LEGACY_SCHEMA
export PGHOST="$temp" PGPORT=55433
"$pg/createdb" -h "$temp" -p 55433 athena_qa
export ATHENA_TEST_DATABASE_URL="dbname=athena_qa host=$temp port=55433"
# Eliminate production secrets and config. The integration tests use controlled mocks.
# Preserve explicitly configured local model and embedding settings only.
for key in $(compgen -e); do
    case "$key" in
        ATHENA_TEST_DATABASE_URL|ATHENA_LOCAL_MODEL|ATHENA_EMBED_MODEL|ATHENA_LOCAL_CONTEXT|ATHENA_LOCAL_READ_TIMEOUT|ATHENA_OLLAMA_URL|ATHENA_QA_PG_BIN) ;;
        ATHENA_*|GEMINI_API_KEY|OPENAI_API_KEY|ANTHROPIC_API_KEY) unset "$key" ;;
    esac
done
# Optional isolated code execution check when Docker and its image already exist.
if command -v docker >/dev/null && docker image inspect python:3.12-slim >/dev/null 2>&1; then
    export ATHENA_SANDBOX_TEST_IMAGE=python:3.12-slim
else
    echo "Docker sandbox live check unavailable (requires Docker and python:3.12-slim image)."
fi
status=0
bash scripts/check.sh || status=$?
if [[ "$status" -eq 0 ]]; then
    echo "Running synthetic real-objective acceptance tests."
    if [[ "$mode" == "--live" ]]; then
        if [[ "$extended" -eq 1 ]]; then
            .venv/bin/python -m scripts.qa_objectives --live --complex || status=$?
        else
            .venv/bin/python -m scripts.qa_objectives --live || status=$?
        fi
    else
        .venv/bin/python -m scripts.qa_objectives || status=$?
    fi
fi
if [[ -n "$cloud" && "$status" -eq 0 ]]; then
    echo "Running opt-in synthetic cloud acceptance (at most 30 model calls for $cloud)."
    if [[ "$qa_confirmed" != 1 ]]; then
        if ! read -r -p "Confirm the selected project is free tier (y/N): " confirmed </dev/tty || [[ ! "$confirmed" =~ ^[yY]$ ]]; then
            echo "Cloud QA requires explicit free-tier authorization."
            return 2
        fi
    fi
    if [[ -z "$qa_key" ]]; then
        if ! read -rs -p "$cloud API key (hidden): " qa_key </dev/tty || [[ -z "$qa_key" ]]; then
            echo "No test credential supplied."
            return 2
        fi
        echo
    fi
    (
        export "$key_name=$qa_key" "$free_name=1"
        unset qa_key
        export ATHENA_OFFLINE=0
        .venv/bin/python -m scripts.qa_objectives --cloud "$cloud" &&
            .venv/bin/python -m scripts.qa_matrix --providers "$cloud" --max-reserved-paise 0
    ) || status=$?
    unset qa_key
fi
if [[ "$extended" -eq 1 ]]; then
    # Capture independent load/restore evidence even when live model acceptance fails.
    echo "Running bounded stress and isolated disaster-recovery rehearsal."
    extended_status=0
    ATHENA_OFFLINE=1 .venv/bin/python -m scripts.qa_stress --pg-bin "$pg" || extended_status=$?
    echo "Extended QA exit status: $extended_status"
    if [[ "$status" -eq 0 ]]; then status=$extended_status; fi
fi
echo "QA exit status: $status"
echo "Report saved: $report"
return "$status"
}
run_qa 2>&1 | tee "$report"
