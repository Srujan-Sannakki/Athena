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
   python3 scripts/deployment_preflight.py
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

## Extended security and recovery gates

See [Security audit](SECURITY_AUDIT.md). Run `bash scripts/qa-local.sh --live --extended`
and `bash scripts/audit-dependencies.sh` before staging. Production additionally caps
`ATHENA_MAX_ACCOUNTS` (1000), `ATHENA_WORKSPACE_LIBRARY_ITEMS` (100),
`ATHENA_RUN_COMMENTS` (200), and `ATHENA_DAILY_EMBEDDINGS` (2000).
Existing offline accounts must verify their mailbox before opening a public workspace.
The request body deadline is 30 seconds; slow large uploads may need to be split.

## Infrastructure security validation

The reference stack limits memory, CPUs and process counts for all three
services. Defaults are in `deploy/production.env.example`; tune to measured
host capacity rather than disabling limits. App and proxy have read-only root
filesystems, restricted capabilities, no-new-privileges and bounded tmpfs.
Only the proxy publishes ports. Keep the database and app ports private.
Allow inbound TCP 80/443 only (plus tightly restricted administrator access),
use an operator-managed firewall and egress policy, and restrict Docker daemon
access to trusted administrators. No host Docker socket belongs in the app.

Normal CI scans the three deployment images for high/critical vulnerabilities,
including unfixed findings, and rehearses the actual Compose stack with local
trusted TLS and synthetic credentials on a disposable hosted runner. Do not use
that drill on a real server. Confirm the latest CI scan for the exact image
digests you deploy and re-scan on rebuilds; tags can change. A passing drill is
not equivalent to public-host verification. Verify real DNS, certificates,
SMTP, monitoring, backup encryption, recovery and firewall rules on staging
before allowing public registration.

The PostgreSQL and proxy services now build from their respective deployment
Dockerfiles, applying OS security updates and rebuilding the privilege-drop
helper and Caddy from pinned upstream source commits with patched Go/module
versions. Build and scan them before deploying; the first build may take several
minutes. Use `docker compose ... build --pull` followed by the deployment steps
to refresh upstream base images. Do not reuse unscanned image tags or bypass
failed checks; unresolved upstream advisories need documented risk review.

## Optional private runner and live provider checks

See [private Python runner](RUNNER.md) for the opt-in mTLS overlay and staging validation.
The default stack keeps execution disabled.

Run `ATHENA_LOCAL_READ_TIMEOUT=180 .venv/bin/python -m scripts.qa_matrix --providers Local`
for synthetic procurement, incident handover, embedding and warehouse reconciliation checks.
For cloud acceptance select configured names such as `--providers Gemini OpenAI Claude`
and pass `--max-reserved-paise N` for a total of up to six calls per provider.
Zero requires explicit free-tier configuration for every cloud provider. The adapter benchmark
uses synthetic data and direct provider calls outside the Studio ledger. Reservations do not cap
actual billing. A missing credential or insufficient combined budget stops preflight.
Run the full worker suite separately with `bash scripts/qa-local.sh --live --extended`.

The warehouse case records direct arithmetic separately. When it fails, one additional
structured extraction can qualify the assisted path. The harness checks every quantity and
source number before computing the order in Python. A passing assisted path applies only
to this benchmark. It does not validate unaided model arithmetic or automatically correct
ordinary Studio drafts.

For a cloud worker rehearsal, use a clean test environment with a disposable PostgreSQL
and pgvector ATHENA_TEST_DATABASE_URL, no SMTP or production credentials and only the
test provider's key and explicitly confirmed free-tier setting. Run
`.venv/bin/python -m scripts.qa_objectives --cloud Gemini` (or another configured
free-tier provider). Each selected provider can receive three synthetic tasks with at
most eight model calls each. This uses the API, approval, PostgreSQL queue, review and
download path. The local QA launcher intentionally strips cloud credentials. Never set
the free-tier flag to bypass a paid reservation.

For an isolated Mac rehearsal run `bash scripts/qa-local.sh --cloud=Gemini --extended`.
This creates a disposable database, runs the normal integration tests without provider
credentials, then requests the selected free-tier credential in the terminal if needed.
It exercises up to 24 worker calls and six direct benchmark calls. The key is not saved.
Use `--cloud=OpenAI` or `--cloud=Claude` only with a genuinely free test project.

### Encrypted backups

Install age on the backup and recovery hosts. Generate an identity on the recovery
host with `age-keygen -o /secure/path/identity`. Keep that private key offline and
copy only its public recipient to the backup host. Use a local encrypted scratch disk
for TMPDIR, with capacity for the logical dump. The destination may be a private
off-host mounted filesystem. Schedule a daily invocation of this command with
your service manager and alert on failures or missing recent checksums.

```sh
ATHENA_BACKUP_AGE_RECIPIENT=age1YOUR_PUBLIC_RECIPIENT bash deploy/backup.sh /private/offsite-backups
```

The script verifies the PostgreSQL archive, writes only ciphertext to the destination
and publishes a SHA-256 checksum. Unencrypted backups remain available for local use.
Rehearse from a recovery host with the separately stored identity and preinstalled
matching PostgreSQL/pgvector image.

```sh
ATHENA_BACKUP_IDENTITY=/secure/path/identity bash deploy/rehearse-restore.sh /private/offsite-backups/example.dump.age
```

The hosted infrastructure drill uses a temporary key and synthetic database to test
this path. Configure real storage, retention, scheduling and restore-key custody on
the chosen host. No offsite destination is provisioned by these scripts.

### External readiness probe

Run from a separate monitoring host with the metrics token supplied through its
secret store (never as an argument). The probe requires HTTPS, verifies TLS,
does not follow redirects, and exits nonzero for unhealthy endpoints, missing
or stale worker heartbeats, or stale encrypted backups when a backup directory
is configured. Schedule it every five minutes and alert on consecutive failures:

```sh
python scripts/production_check.py https://studio.example.com --backup-dir /private/offsite-backups
```

Omit the backup directory if the monitor cannot see the archive storage and use
a separate backup-age alert instead. Set worker and backup age thresholds to
match approved run time limits and backup frequency. The backup freshness check
only checks archive/manifest presence and age; it does not replace checksum
verification or isolated restoration. Use a metrics collector separately to
alert on changes in error, rate-limit and SMTP counters.

### Static release preflight

`python3 scripts/deployment_preflight.py` resolves Compose configuration without
starting services, exposing credentials, or contacting providers. For this
product's launch it requires the real domain, separate hex secrets, authenticated
SMTP and Google OAuth, at least one configured usable model path and a daily
model-call limit. It checks the reference service isolation settings. With
`--runner` it adds the private runner overlay and checks its HTTPS configuration
and certificate file presence. It does not authenticate certificates, SMTP,
DNS or provider credentials, or inspect the running host. Use the same env file
and shell environment for preflight and deployment. The launch checklist is
still mandatory.
