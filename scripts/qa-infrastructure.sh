#!/usr/bin/env bash
# Disposable hosted-runner test, never run against an existing production stack.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || {
  echo "This drill is restricted to disposable GitHub-hosted runners." >&2; exit 2;
}
umask 077
tmp="$(mktemp -d)"
project="athena-infra-$(openssl rand -hex 6)"
admin="$(openssl rand -hex 32)"
password="$(openssl rand -hex 32)"
metrics="$(openssl rand -hex 32)"
for secret in "$admin" "$password" "$metrics"; do echo "::add-mask::$secret"; done
cat > "$tmp/env" <<EOF
ATHENA_DOMAIN=localhost
ATHENA_PUBLIC_ORIGIN=https://localhost:18443
POSTGRES_PASSWORD=$admin
ATHENA_DB_PASSWORD=$password
ATHENA_METRICS_TOKEN=$metrics
EOF
cat > "$tmp/override.yml" <<'EOF'
services:
  proxy:
    ports: !override
      - "127.0.0.1:18080:80"
      - "127.0.0.1:18443:443"
EOF
compose=(docker compose --project-name "$project" --env-file "$tmp/env" -f deploy/compose.yml -f "$tmp/override.yml")
cleanup() {
  if [[ $? != 0 ]]; then "${compose[@]}" logs --tail 40 || true; fi
  "${compose[@]}" down -v --remove-orphans || true
  rm -rf -- "$tmp"
}
trap cleanup EXIT
"${compose[@]}" config --quiet
"${compose[@]}" up --build -d --wait --wait-timeout 180
"${compose[@]}" exec -T proxy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
for _ in {1..30}; do
  if "${compose[@]}" exec -T proxy cat /data/caddy/pki/authorities/local/root.crt > "$tmp/ca.crt" 2>/dev/null &&
      curl --silent --fail --cacert "$tmp/ca.crt" https://localhost:18443/healthz > /dev/null; then break; fi
  sleep 1
done
base=https://localhost:18443
request=(curl --silent --show-error --max-time 15 --cacert "$tmp/ca.crt")
"${request[@]}" --fail -D "$tmp/headers" "$base/healthz"
grep -iq '^strict-transport-security: max-age=' "$tmp/headers"
grep -iq '^x-frame-options: DENY' "$tmp/headers"
grep -iq '^content-security-policy:.*frame-ancestors' "$tmp/headers"
[[ "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:18080/)" == 308 ]]
status() { "${request[@]}" -o /dev/null -w '%{http_code}' "$@"; }
[[ "$(status "$base/studio-api/home")" == 401 ]]
[[ "$(status "$base/ops/metrics")" == 404 ]]
[[ "$(status -H "Authorization: Bearer $metrics" "$base/ops/metrics")" == 200 ]]
[[ "$(status -H 'Origin: https://elsewhere.invalid' -H 'X-Athena-Request: 1' -H 'Content-Type: application/json' -d '{}' "$base/studio-api/auth/login")" == 403 ]]
[[ "$(status -H 'X-Athena-Request: 1' -H 'Content-Type: application/json' -d '{"email":"synthetic@example.org","password":"test12"}' "$base/studio-api/auth/register")" == 503 ]]
[[ "$("${compose[@]}" exec -T app id -u)" != 0 ]]
"${compose[@]}" exec -T app test ! -e /app/studio/migrate.py
for service in app proxy db; do
  docker inspect "$("${compose[@]}" ps -q "$service")" |
    python3 -c 'import json,sys
c=json.load(sys.stdin)[0]["HostConfig"]; service=sys.argv[1]
assert c["Memory"] > 0 and c["NanoCpus"] > 0 and c["PidsLimit"] > 0
assert "no-new-privileges:true" in c["SecurityOpt"]
if service in ("app","db"): assert not c["PortBindings"]
if service in ("app","proxy"): assert c["ReadonlyRootfs"] and "ALL" in c["CapDrop"]
assert not c["Privileged"]
' "$service"
done
[[ "$("${compose[@]}" exec -T db psql -U postgres -d athena -tAc "SELECT NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls) FROM pg_roles WHERE rolname='athena'")" == t ]]
[[ "$("${compose[@]}" exec -T db psql -U postgres -d athena -tAc "SELECT count(*) FROM pg_extension WHERE extname='vector'")" == 1 ]]
echo "Infrastructure drill passed: verified HTTPS, headers, denied access, production registration fail-closed, service isolation and resource ceilings, restricted database role and pgvector."

# Test the actual encrypted backup/restore scripts against this disposable stack.
age-keygen -o "$tmp/identity" 2>/dev/null
recipient="$(age-keygen -y "$tmp/identity")"
COMPOSE_PROJECT_NAME="$project" ATHENA_BACKUP_ENV_FILE="$tmp/env" ATHENA_BACKUP_AGE_RECIPIENT="$recipient" \
    bash deploy/backup.sh "$tmp/backups"
archive="$(find "$tmp/backups" -name '*.dump.age' -type f -print -quit)"
[[ -n "$archive" && -f "$archive.sha256" ]]
[[ -z "$(find "$tmp/backups" -name '*.dump' -type f -print -quit)" ]]
db_image="$(docker inspect "$( "${compose[@]}" ps -q db)" --format '{{.Image}}')"
ATHENA_BACKUP_IDENTITY="$tmp/identity" ATHENA_RESTORE_IMAGE="$db_image" bash deploy/rehearse-restore.sh "$archive"
echo "PASS: authenticated encrypted backup and disposable restore"
