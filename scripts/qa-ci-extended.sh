#!/usr/bin/env bash
# Hosted GitHub CI only: a randomly named, password-protected loopback database.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || { echo 'Hosted GitHub Actions runner required.' >&2; exit 2; }
mode="${1:-}"
[[ -z "$mode" || "$mode" == --live ]] || exit 2
umask 077
unset ATHENA_DATABASE_URL ATHENA_LEGACY_SCHEMA PGSERVICE PGSERVICEFILE PGHOSTADDR PGOPTIONS PGPASSWORD PGUSER PGPORT PGHOST PGDATABASE
work="$(mktemp -d /tmp/athena-ci-qa.XXXXXX)"
name="athena_qa_$(openssl rand -hex 8)"
pgcontainer="athena-qa-$(openssl rand -hex 8)"
modelcontainer="athena-ollama-$(openssl rand -hex 8)"
pg_started=0
model_started=0
cleanup() {
    if [[ "$model_started" == 1 ]]; then docker rm -f -v "$modelcontainer" >/dev/null || true; fi
    if [[ "$pg_started" == 1 ]]; then docker rm -f -v "$pgcontainer" >/dev/null || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
export ATHENA_QA_CONTAINER="$pgcontainer" PGPASSWORD="$(openssl rand -hex 32)"
echo "::add-mask::$PGPASSWORD"
docker run -d --name "$pgcontainer" -p 127.0.0.1::5432 \
    -e POSTGRES_USER="$name" -e POSTGRES_DB="$name" -e POSTGRES_PASSWORD="$PGPASSWORD" \
    pgvector/pgvector:pg17 >/dev/null
pg_started=1
export ATHENA_QA_PORT="$(docker port "$pgcontainer" 5432/tcp | sed -n 's/^127\.0\.0\.1://p')"
[[ "$ATHENA_QA_PORT" =~ ^[0-9]+$ ]] || { echo 'Missing loopback database port.' >&2; exit 1; }
export ATHENA_TEST_DATABASE_URL="dbname=$name host=127.0.0.1 port=$ATHENA_QA_PORT user=$name"
export ATHENA_OFFLINE=1
ready=0
for attempt in $(seq 1 60); do
    if .venv/bin/python -c 'import os,psycopg; c=psycopg.connect(os.environ["ATHENA_TEST_DATABASE_URL"],connect_timeout=2); c.execute("SELECT 1"); c.close()' 2>/dev/null; then ready=1; break; fi
    sleep 2
done
if [[ "$ready" != 1 ]]; then docker logs --tail 50 "$pgcontainer" >&2; exit 1; fi
# Run matching PostgreSQL 17 clients inside the disposable container. Its private
# TCP port is 5432; the host's ephemeral loopback mapping is translated to that port.
bin="$work/clients"
mkdir "$bin"
for executable in pg_dump pg_restore; do
    cat > "$bin/$executable" <<EOF
#!/usr/bin/env bash
set -euo pipefail
args=()
for arg in "\$@"; do args+=("\${arg/port=\$ATHENA_QA_PORT/port=5432}"); done
exec docker exec -i -e PGPASSWORD "\$ATHENA_QA_CONTAINER" $executable "\${args[@]}"
EOF
    chmod 700 "$bin/$executable"
done
if [[ "$mode" == --live ]]; then
    docker run -d --name "$modelcontainer" -p 127.0.0.1:11434:11434 ollama/ollama:latest >/dev/null
    model_started=1
    for attempt in $(seq 1 60); do
        if curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null; then break; fi
        sleep 2
    done
    docker exec "$modelcontainer" ollama pull llama3.2
    docker exec "$modelcontainer" ollama pull nomic-embed-text
    export ATHENA_OLLAMA_URL=http://127.0.0.1:11434 ATHENA_LOCAL_MODEL=llama3.2 ATHENA_EMBED_MODEL=nomic-embed-text
    .venv/bin/python -m scripts.qa_objectives --live --complex
    # CPU-only runners can take over 45 seconds for the independent inference.
    # Keep the acceptance oracle and all evidence checks unchanged.
    ATHENA_LOCAL_READ_TIMEOUT=180 .venv/bin/python -m scripts.qa_providers --provider Local
else
    .venv/bin/python -m scripts.qa_stress --ci --pg-bin "$bin"
fi
