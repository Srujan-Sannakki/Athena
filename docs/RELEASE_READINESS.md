# Release readiness — December 26, 2026

This is a source-level readiness review, not a production penetration test,
independent security certification, or approval to launch. The repository remains
on the existing main branch.

Latest hosted extended QA: [run 51950003637](https://github.com/Srujan-Sannakki/Athena/actions/runs/51950003637) passed all 247 application tests, dependency audit, 12-user/24-job bounded workload, recovery of 31 synthetic database tables, and local-model live acceptance (including reviewed procurement). The pre-audit normal-terminal QA also passed 239 tests.
See the [system security audit](SECURITY_AUDIT.md) for current changes, revised test
counts and outstanding release gates.

## Evidence and release gates

| Gate | Current result |
|---|---|
| Full current PostgreSQL and pgvector integration | Blocked in the restricted agent environment: PostgreSQL initdb cannot create a shared memory segment (shmget denied). Current unit-only run: 239 discovered, 101 passed, 138 skipped. A previous December 25 run of 216 tests, live local writing/document work and pgvector retrieval passed; that does not verify the newer suite. |
| Actual SQLite migration | Both source files and all three retained SQLite backups pass integrity checks with no foreign-key violations. Row-content fingerprints matched all tables between each retained backup and its corresponding source (12 Studio tables, 3 legacy tables in each legacy backup). The existing PostgreSQL server was stopped: cross-database row comparison remains pending. |
| Live model execution | Latest live Ollama adapter run passed both synthetic sourced objectives (procurement and incident handover), token-accounting checks, unit-normalized embeddings and related-evidence ranking. Earlier runs omitted required facts; a bounded correction and repeatable sourced decoding were added. These fragment checks are not proof of complete factual accuracy. Full real HTTP/worker live acceptance remains a database-dependent gate. No cloud-provider acceptance is claimed without configured credentials and approved reservations. |
| Account lifecycle | Existing PostgreSQL integration suite covers signup, pending OTP, resend, expiry, replay, attempt limits, cross-account denial, password recovery, OAuth state/collision, and password/Google deletion. These use controlled mail/OAuth fixtures. Current full rerun and real external mailbox/provider roundtrip on staging remain gates. |
| Concurrent users/agents | Four independent accounts with three concurrent queue workers, task attempts and cross-owner access rejection are covered by a new test. It requires the disposable PostgreSQL database and has not yet run here. |
| Operational safeguards | Unit regression tests exercise bounded auth requests, cross-origin denial, sanitized failure messages, rate limiting, metrics protection and quota configuration. |
| Production deployment | Compose manifest validation succeeded using placeholder values. Docker daemon, public host, domain, production mail sender and DNS were unavailable/undecided. No public deployment, real TLS handshake or live restore rehearsal was performed. |
| Package and secrets checks | Local dependency consistency check passed; heuristic scan of 121 text files found one synthetic private-key fixture and no other matching credentials. These are not a current CVE scan or Git-history secret audit. |

## Security source review

| Area | Existing boundary and release hardening | Residual concern |
|---|---|---|
| Authentication | Scrypt password verification, random hashed session tokens, database throttling, OTP expiry and attempt bounds, one-use reset tokens and session revocation. Added 16 KiB auth requests, sanitized validation errors and a production IP limiter. | Six-character minimum retained at user's request. Prefer longer unique passwords; public spam and credential stuffing need ongoing evaluation. |
| OAuth and email | Browser-bound OAuth state, PKCE, explicit account linking, TLS SMTP, verified mailboxes and single-use recovery. Production team cookies now require HTTPS. | Real provider callback, link/delete flow, sender reputation and mailbox delivery must be tested on staging; SMTP verification-mail retry is user initiated. |
| HTTP and frontend | Exact Origin/custom header checks for POST, trusted hosts, no external page scripts, DOM text rendering. Added server-side CSP, framing denial, referrer policy, content-type protection, permissions policy and per-request reference IDs. Auth JSON is bounded even without Content-Length. | No comprehensive adversarial browser/XSS audit; inline styles remain permitted for Studio UI, and several client-side workflows still need accessibility/usability verification. |
| Authorization and deletion | Owner-scoped SQL queries, explicit membership roles, account deletion confirmation and session fencing. New concurrent isolation test. | Verify every route against cross-account tests; a previously sent external request or retained backup cannot be recalled after deletion. |
| Database and concurrency | PostgreSQL advisory transaction locks serialize state changes, task leases/fencing prevent stale results; pgvector remains required. | Must rerun database concurrency and error recovery in actual PostgreSQL. Connection-per-operation and one global lock limit horizontal scaling. |
| Abuse and shared costs | Run budgets, approval and workspace policies were already enforced. Added bounded IP token buckets, request concurrency cap, operator daily model call/reservation ceiling, retained run/plan caps. Installation-wide counters have no owner identifiers and cannot be reset by deleting an account. | IP buckets are in memory and single-process; restarts/distributed attack traffic can evade them. Install a shared edge rate limiter before scaling. Reservation costs are not invoice caps. |
| Outbound reads and prompt injection | Public HTTPS reader validates DNS addresses, pins the validated address with TLS hostname, checks redirected destinations and bounds response size. Retrieved content is screened; tasks have typed inputs and explicit permissions. | Pattern detection is not complete. Operator-installed tool endpoints are trusted configuration, not an arbitrary third-party plugin sandbox; restrict egress and monitor destinations in production. |
| Generated code | Local sandbox can run with isolated container controls; production Compose has no Docker socket, so those tools are unavailable in that configuration. | Validate sandbox limits with the actual container runtime; do not mount an unrestricted host Docker socket to enable public agent code execution. |
| Privacy and secrets | Environment and credential configuration files ignored, private local backups, masking, content-free usage ledger, no raw request paths/bodies in new operational logs, only generic model/SMTP error type. | Model masking is incomplete; input/result snapshots and logical archives contain plaintext. Encrypt storage and backup destinations, set retention, restrict operator access. |
| Availability and diagnostics | Generic readiness, cheap liveness, protected process-level metrics, request references, worker backoff and bounded Docker logs. | Hosted monitoring/alert provider, long-running load test and disaster-recovery practice not configured. Metrics are per process and reset on restart. |
| Deployment | Non-root app, read-only filesystem, separate PostgreSQL role, internal DB network, HTTPS reverse proxy, backup and disposable restore procedure. | No production deployment, domain, cert, sender, encrypted off-site copy or retention policy yet. A dependency vulnerability scan and independent security review remain launch gates. |

## Operator acceptance checklist

1. From the repository, use a normal terminal to run
   `bash scripts/qa-local.sh --live`; review the report, do not ignore skips.
2. While the existing database is running, run the read-only
   `scripts/verify-migration.sh` with the actual DSN and reconcile any edits
   or deletions made after migration. Preserve all old backups.
3. Configure a staging host and dedicated mail sender. Register a synthetic
   personal account, verify OTP, test incorrect/expired/replayed codes, reset
   the password through the received link, and delete the test account only.
   Test Google with a separate authorized test user. Do not delete a real
   user's account for QA.
4. Test realistic multi-agent objectives and all enabled providers with explicit
   operator budgets and no sensitive information. Open-ended model content
   remains a draft unless independently verified.
5. Verify health and metrics without exposing tokens; run concurrent runs,
   monitor worker recovery, exercise request throttling, and test backup restore
   to an isolated staging instance.
6. Configure the domain/DNS/TLS, mail DNS records, secret store, encrypted
   off-host archival, retention and alerts. Review the
   [deployment guide](DEPLOYMENT.md) before inviting public users.

Run evidence is kept locally in the ignored QA directory. Never commit
credentials, database dumps, source-user content, tokens or private test output.
