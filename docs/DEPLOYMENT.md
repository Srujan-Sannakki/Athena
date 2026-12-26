# Athena Studio production deployment

The repository includes a single-instance reference Docker Compose deployment
for Studio only, not the legacy backend. Deploy on a server you control with
Docker Compose, public DNS pointing to that server, and ports 80/443 available.
The app runs non-root with a read-only filesystem, Caddy terminates TLS, and
PostgreSQL 17 with pgvector is on an internal network with a separate application
database role. No host Docker socket is mounted, so executable-code sandbox tools
are unavailable in the reference deployment.

1. Copy `deploy/production.env.example` to `deploy/production.env`, set
   restrictive permissions (0600), and configure your own domain and HTTPS origin.
2. Generate independent random hex database passwords (for example
   `openssl rand -hex 32` twice). Set the database admin and application
   passwords separately. Never commit the env file.
3. Configure optional Google OAuth, SMTP, cloud providers and their price
   reservations as described in STUDIO.md. The app does not require OAuth or SMTP
   to run. For private-model tasks, configure a reachable trusted private Ollama
   service and download the desired chat/embedding models there. Do not use an
   external cloud proxy as the Local provider.
4. From the Athena project directory:
   ```sh
   docker compose --env-file deploy/production.env -f deploy/compose.yml config --quiet
   docker compose --env-file deploy/production.env -f deploy/compose.yml up -d --build
   docker compose --env-file deploy/production.env -f deploy/compose.yml ps
   ```
5. Visit your HTTPS URL and check `/healthz`. Create a test account, verify
   email, install a marketplace kit, run a local CSV audit, and check approval
   and notification behavior. Test Google sign-in with a separate test account.

Do not point a fresh deployment at the existing local user's files or replace
its PostgreSQL data directory. To move existing data, stop writers, take a
verified PostgreSQL logical backup, restore into a separate staging instance,
verify account/run/library/memory counts and access, and only then plan cutover.
Preserve the original database and old SQLite backup until independently verified.
Use encrypted off-site backups and practice restoring them; never expose the
database port or commit credentials. The database initialization script runs
only on a new volume. Changing passwords for an existing volume requires
coordinated role/password rotation, not volume deletion.

Release gate: run `bash scripts/check.sh` against a disposable PostgreSQL 17
+ pgvector database via `ATHENA_TEST_DATABASE_URL`. Unit-only mode does not
validate database integrations. CI uses PostgreSQL plus optional sandbox tests.
Before public launch review SMTP/OAuth configuration, live provider pricing,
backup restoration, real-model task quality, abuse limits, and monitoring. The
Compose files are a deployment starting point, not a claim that Athena is live
or that these controls have passed a production security audit.

## Before choosing a hosting provider

No public domain or mail vendor is preconfigured. Choose a server that supports
Docker Compose and persistent disk first; point a domain's DNS record at that
server. Use the exact same HTTPS host for `ATHENA_DOMAIN`, `ATHENA_PUBLIC_ORIGIN`,
Google's OAuth callback and the application's mail links. The reference Compose
file does not provision a server, buy a domain, change DNS or obtain certificates
until you run it on the chosen host.

For production email, choose a transactional SMTP service (not your personal
mailbox). In its console verify a sending domain or address and follow its DNS
instructions for SPF, DKIM and DMARC. Create a dedicated SMTP credential and put
the host, port, mode, From address, username and password in the private
`deploy/production.env` file. Restart the app. Registration via email will be
unavailable until SMTP is configured; Google sign-in may be configured separately.
Use a separate staging mailbox for a full registration/OTP/resend/recovery test
before enabling public registration. Never paste credentials into chats or logs.

## Installation limits and monitoring

`ATHENA_DAILY_MODEL_CALLS` (default 200) and
`ATHENA_DAILY_RESERVED_PAISE` (default 0) are installation-wide UTC daily
dispatch limits. Set a positive reservation budget only after checking provider
prices and your actual provider account limits. Each dispatch is counted in
PostgreSQL before a request is sent; account deletion does not erase these
anonymous aggregate counters. These are **reservation** limits, not a guarantee
of provider invoices. A daily call limit of zero disables model dispatch.
`ATHENA_WORKSPACE_RUNS` (100) limits retained unexpired jobs per workspace;
`ATHENA_WORKSPACE_DAILY_PLANS` (30) limits creation of planning sessions over
a rolling day. A quota-blocked scheduled run is deferred rather than blocking
other workspaces. These are operator-owned variables, not user settings.

The production HTTP middleware applies per-process IP request limits to auth,
API, webhooks and diagnostics, a 32-request API concurrency limit, and small
auth-body limits. Existing upload size checks still apply. These are basic
single-instance safeguards; a distributed deployment needs an external shared
rate limiter, infrastructure egress policy and a load test.

- `/livez`: process liveness.
- `/healthz`: database/schema readiness, with only generic status surfaced.
- `/ops/metrics`: bearer-protected aggregate request counts, worker heartbeats,
  SMTP outcomes and concurrency. Generate a distinct random token of at least
  32 characters for `ATHENA_METRICS_TOKEN`; no token means this route returns
  404. Keep the token in your monitoring service's secret store. It is not a
  Studio user token and exposes no request text or identifiers.
- API errors include a random request reference ID; application logs use route
  categories, HTTP status and latency without raw URLs, query strings, email
  addresses, prompt text or credential values. Workers back off during failures.
- Configure your monitoring service to check readiness and alert on sustained
  5xx/429 responses, stale worker heartbeats (allow for long model calls), mail
  failures and backup age. The repository supplies signals, not a hosted alert
  service. Docker log rotation is configured.

## Backup and restoration

Run from the project directory after production deployment:

```sh
bash deploy/backup.sh /absolute/path/to/private-backups
bash deploy/rehearse-restore.sh /absolute/path/to/private-backups/<generated-name>.dump
```

The first command creates a private custom-format logical PostgreSQL archive,
checks that its catalog is readable and writes a SHA-256 checksum. It does not
change the live database. The second validates the checksum, starts a new
network-disabled disposable Docker container using the preinstalled
`pgvector/pgvector:pg17` image, restores the archive there, verifies the
extension and reads account/job/memory counts. It removes only that disposable
container and its anonymous volume. Never use the production database as a
restore target. An archive listing alone is not proof of restoration.

Choose automatic daily backup scheduling, encryption for any backup copied off
host, a documented retention period and periodic rehearsals. Backup files
contain private data and may retain accounts deleted from the live database
until their retention expires. No production storage, schedule, encryption key
or remote destination has been configured by these scripts.

## Verification commands

```sh
# On the Mac in a normal terminal, not the restricted agent runner:
bash scripts/qa-local.sh --live
# While the actual migrated PostgreSQL server is running:
ATHENA_DATABASE_URL="dbname=postgres host=$PWD/.athena-pg port=55432" bash scripts/verify-migration.sh
# Live adapter checks (no PostgreSQL required, uses synthetic data):
.venv/bin/python -m scripts.qa_providers
```

The migration audit is read-only. New PostgreSQL rows are allowed; existing
source rows that were deliberately edited or deleted after migration must be
reconciled with the operator before sign-off. Never re-import or overwrite a
populated database to repair a comparison mismatch.

For a configured cloud provider use the adapter script with `--provider Gemini`
(or OpenAI/Claude) and an explicit `--max-reserved-paise` allowing at most
four calls, including one correction per case. This does not validate provider
billing or the full database/worker pipeline. Keep credentials in the local
secret configuration or environment; the script never prints them.

See [release readiness and security review](RELEASE_READINESS.md) for evidence
and remaining gates.
