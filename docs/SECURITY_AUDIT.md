# Athena system security and release audit — December 26, 2026

Scope: Studio browser, auth, API, queue/leases, models and memory, tool integrations,
file parsers/export, PostgreSQL and migration, Docker sandbox, legacy interfaces, scripts,
CI dependencies, deployment, backup and recovery. Reviewed locally on main after `e357908`.
This is a source and bounded-test review, not a penetration test or security certification.
The six-character password minimum is intentionally unchanged.

## Evidence

- Existing user-run QA report `20261226-173321-87608.log`: 239/239 passed in
  50.077 seconds, including real Docker sandbox checks. Local document, writing,
  embeddings, deterministic data and notes acceptance passed. This is **pre-audit** evidence.
- Updated tests: 247 discovered, 105 passed, 142 PostgreSQL-dependent tests skipped,
  zero failing in the unit-only run. A new full QA attempt hit macOS `shmget` permission
  denial in the managed execution environment. Docker socket access was denied too.
- Live Ollama adapter checks passed both synthetic procurement and incident handover
  objectives, token accounting, normalized embeddings and semantic ranking. Exact-fragment
  and citation checks do not establish comprehensive factual correctness.
- `pip check` passed; credential-pattern inventory of 124 source text files found only
  a synthetic private-key fixture. No tracked environment files, databases or keys were
  found by filename check. This is neither full secret detection nor a Git-history audit.
- Compose manifest passed `docker compose ... config --quiet` with placeholder secrets.
  Caddy configuration is based on documented directives; container validation is pending.
- Dependency auditor could not be installed: package CDN access timed out. No CVE-free
  claim is made. Added separate dependency audit CI and a local dependency/static scanner.

## GitHub release-gate follow-up

GitHub Actions run `51947909881` on commit `0f7a0b9` completed all 247
application tests in 74.145 seconds, zero skips or failures, and passed the
deterministic acceptance smoke tests. The separate dependency audit failed
with one advisory: `pypdf 6.21.4`, `CVE-2026-150312`
([upstream advisory](https://github.com/py-pdf/pypdf/security/advisories/GHSA-vxwm-8m4v-3m2w)).
The dependency constraint is now `pypdf>=7.2,<8`, allowing the reported fixed
release. Do not treat the advisory as resolved until the updated dependency and
application CI gates pass. Both passed on commit `1f58470` (run `51948541123`).
Live cloud objectives and actual production recovery remain separate gates.

## Extended QA verified in hosted CI

[Run 51950003637](https://github.com/Srujan-Sannakki/Athena/actions/runs/51950003637)
(commit `5dbee14`) passed all four jobs. The managed Mac session could not start
PostgreSQL or access Docker, so hosted CI uses a randomly named, password-protected
PostgreSQL 17/pgvector container mapped only to loopback. No production data or
provider credentials are used. The first hosted Unix-socket attempt failed before
execution; the corrected loopback run passed.

| Gate | Verified result |
|---|---|
| Application integration | 247/247 passed, zero skips or failures, 84.893s; deterministic acceptance passed |
| Dependency audit | Passed |
| Bounded stress | 12 independent users, 24 approved jobs, three concurrent workers, 48 cross-owner denials, one attempt per task, verified outputs in 7.58s |
| Logical recovery | Fresh database restored from custom archive; identical row fingerprints for 31 fixture tables and pgvector present, 0.47s |
| Live document analysis | Llama 3.2, sourced facts and citations, one model call, 14.09s |
| Live writing/review | Two model calls, required notice facts and usage ledger, 30.85s |
| Live semantic memory | nomic-embed-text embeddings + pgvector cosine retrieval passed |
| Complex multi-agent objective | Procurement memo with source-fragment/citation checks, review and usage ledger, two calls, 63.43s |

A separate local live adapter challenge found that the model initially copied the delivery
deadline instead of calculating the buffer. The test now explicitly requests the arithmetic
formula and independently checks the selected supplier, INR 18,000 total and seven-day
buffer in the answer (expected derived values are not supplied to the model). After that
change, the strengthened local adapter check passed. It is included in future hosted live
QA; this does not demonstrate correctness for arbitrary model calculations.

These are synthetic, bounded QA results, not a production capacity estimate,
proof of complete model factual accuracy, external cloud-provider acceptance, or
a restore of actual customer data. Public deployment, historical migration
reconciliation, independent penetration testing and encrypted production recovery
remain separate gates. Hosted live QA is triggered manually or with `[live qa]`
in a push commit message; bounded stress/restore and application/dependency checks
run on normal CI.

## Findings and mitigations

Severity is an engineering prioritization for a future publicly accessible deployment.
“Fixed” means a code change is present, not necessarily an integration test has run.

| Finding | Priority | Change and remaining validation |
|---|---|---|
| OAuth link could finish after authorizing session ended | High | Bind link state to original session digest, verify session and password verifier at issuance and recheck in callback transaction. Old in-progress link states fail closed. Regression requires PostgreSQL. |
| Previously unverified offline accounts could open workspace after production switch | High | Production verifies mailbox status on all personal access and legacy webhook paths. Existing unverified users can sign in to request OTP, not access the workspace until verified. Existing queued work from before deployment requires review. |
| PDF/Office parser resources shared with web process | High | Complex document parsing now uses a credential-stripped subprocess, two concurrent slots, 20s wall limit, 12s CPU limit, Linux 512 MiB address-space cap. Not an OS security sandbox; use a separately isolated parser service before high-risk public uploads. Existing parser tests and timeout regression passed. |
| Slow request bodies hold request slots | Medium | Absolute 30s application body deadline; proxy header/body/idle timeouts and 12 MiB request cap. Large/slow uploads may be rejected; validate Caddy in staging. |
| Unlimited saved library items, comments and personal registrations | Medium | Operator-defined production quotas, serialized inside database transactions. Default 100 library items per owner, 200 comments per run, 1000 accounts total. Existing items remain accessible and editable. |
| Embedding calls were outside the global model call limit | Medium | Separate durable daily embedding-item allowance (2000), two parallel production embedding calls, keyword fallback on exhaustion. Account deletion does not reset the installation allowance. |
| Streaming page can take longer than per-read socket timeout | Medium | Public research checks a 25s elapsed deadline during downloads/redirects; DNS and socket blocking remain dependent on system timeouts. |
| Unexpected post-response exception can reach server logs | Medium | Middleware raises a sanitized replacement error rather than propagating exception details after a response starts. |
| Dependency inventory not tied to release advisory check | High operational | New CI audit resolves requirements and fails on findings/unavailable audit; local scanner reads actually installed packages. Dependency CVE status remains unknown until run. |
| Recovery drill only checked archive existence/counts | High operational | New isolated QA rehearsal restores synthetic stress data into a fresh database, checks pgvector and compares every table's row fingerprints. Production actual RPO/RTO still need an encrypted off-host restore exercise. |

## System boundary review and launch requirements

| Subsystem | Review | Residual launch gate |
|---|---|---|
| Frontend | Vanilla local scripts, textContent rendering, no unsafe HTML sink found in Studio JS; CSP, no cross-origin writes, reset fragment removed from history. | Real browser manual auth/OTP/reset/delete, cross-account authorization and XSS testing. CSP still allows inline styles; confirm no production console errors. |
| Password, OTP, sessions, OAuth | Scrypt, random hashed tokens, expiry, one-use recovery, OTP attempts and source IP/account throttles, PKCE/browser-bound OAuth state, session revocation. | Minimum six characters remains per owner decision; credential stuffing risks remain. Real external OAuth callback/mail delivery and resend/recovery/deletion drills. No MFA for password sign-in. |
| API/authorization | Owner-scoped reads and mutations, role permissions, POST header/origin check, trusted hosts, upload caps, per-process request limits, opaque webhook secrets and idempotent receipts. | Add shared edge rate limiting, per-account resource accounting, distributed load tests, externally authorized API review. Webhooks from unverified personal owners are now denied. |
| Database | PostgreSQL-only service, parameter binding, scoped schema, serialized transactions, task lease fencing and pgvector. | Global advisory lock and connection-per-operation limit throughput. No row-level security independent of code. Verify actual historical rows, database permissions and query plans; encrypt actual storage. |
| Multi-agent/approval | Typed DAG inputs, approval, external cost reservations, lease renewal/recovery, bounded corrections and source checks. | Complex live cloud/provider runs and adversarial task prompts; output may contain wrong or harmful instructions. Never trust model verdict as proof. |
| Model privacy/memory | Scoped retrieval, private lineage local-only, masking and explicit egress/tool controls. | Pattern masking not comprehensive; local endpoint must be operator-controlled and genuinely local. No prompt-injection detector guarantees safety. Global reservation ceiling not an invoice cap. |
| Research/MCP | Public HTTPS URL and DNS pinning for generic reader, revalidation of redirects, bounded excerpts and administrator-installed typed integrations. | Enforce network egress externally; MCP read-only declaration is not proof, and operator-added services can expose sensitive data. Provider APIs and GitHub adapters depend on trusted destinations. |
| Sandbox | Separate Docker container, no host mounts, no network, dropped capabilities, resource caps, no host fallback. Tests/nonce and hollow-module check help detect accidental fake success. | Code and generated tests in same interpreter can influence reported verdict, so output is labeled reported/untested, not independently verified. Keep sandbox disabled on public Compose until a dedicated isolated executor exists. Never expose Docker socket. |
| Legacy apps | Local-only launchers; legacy dashboards lack Studio account isolation and are not copied into public app image. | Never reverse-proxy legacy services publicly. |
| Dependency & supply chain | Python requirements constraints, local consistency check, no JS package manager or CDN, new pip-audit CI and Bandit local script. | Resolve and review actual advisory findings; scan OS/container base images, pin verified image digests and dependency versions/hashes for deployment, review CI action revisions. |
| Deployment | Non-root read-only app, restricted caps, internal DB subnet, Caddy TLS, explicit forwarded proxy IP, bounded logs and authenticated metrics. | Validate actual Caddy, certificates, DNS, secrets, SMTP sender, monitoring alerts and resource limits on selected host. Shared budgets are not per-tenant billing. |
| Backup/deletion | Logical backup archive check and checksum, isolated restoration path, account-owned data purging. | Backup archives include deleted-account history and secrets; encrypt and set retention. Practice restore with staging data, confirm recovery time and backup frequency. No actual production backup has been created. |

## Reproduce safely

Run in a normal Mac terminal with PostgreSQL 17/pgvector, Ollama and Docker ready:

```bash
bash scripts/qa-local.sh --live --extended
bash scripts/audit-dependencies.sh
```

Extended live QA also adds a source-constrained procurement memo with a model reviewer.
Extended QA uses 12 independent synthetic users, 24 deterministic objectives,
three concurrent execution workers and cross-workspace read/download denials.
It is bounded, not a high-volume production load or penetration test. It then
makes a logical dump of the disposable QA database, restores into a randomly named
fresh database on the same private cluster, compares sorted fingerprints of every
fixture table and checks the vector extension. It refuses other DSNs and removes
only its generated database. Logs are local under `.athena-qa`. It uses no paid
providers, real user data, actual production database or external emails.

For historical migration, keep the application DB running and use the documented
read-only migration verification separately. For cloud model acceptance, provide
explicit provider budget and credentials locally (never in chat or source control).
Do not publish staging/production until the gates above are cleared.

Scanner reference: [pip-audit](https://github.com/pypa/pip-audit).
Proxy reference: [Caddy server global options](https://caddyserver.com/docs/caddyfile/options)
and [request body directive](https://caddyserver.com/docs/caddyfile/directives/request_body).

## Follow-up security validation (2026-12-26)

The runtime Python audit now scans every installed package (including packaging
tools and transitive dependencies), not merely direct requirements. The earlier
pypdf advisory was addressed by the 7.2+ floor. The local re-audit detected
PYSEC-2026-3721 / CVE-2026-13346 in pip 26.1.2 (two advisory records for the same
CVE); the requirements now enforce pip 26.2 or later in the 26.x series.

Bandit initial scan found 30 medium-severity patterns: 27 SQL interpolation
warnings, two XML parser warnings and one temporary-directory warning. SQL
fragments were reviewed: clock expressions, table-name allowlists, fixed JSON
field expressions, fixed aggregation/column expressions, escaped database
identifiers and parameter-bound values. The migration uses only operator-selected
legacy databases and fixed table groups. No direct user-controlled SQL
interpolation was identified in those findings. Keep reporting all medium/high
confidence findings and gate high-severity findings (all confidence levels) and
medium/high severity with high confidence; do not treat this as a proof against
SQL injection. The sandbox temporary-directory warning concerns the container's
own bounded private tmpfs, not a shared host directory. Added nodev to that
mount. Switched Office XML to defusedxml with explicit DTD/entity/external
reference rejection, covered by DOCX and XLSX regression cases.

CI also scans the built Athena image, PostgreSQL/pgvector and Caddy for
high/critical advisories. The pinned Trivy action reports both fixed-version
and no-known-fix findings; a fixable high/critical finding or scanner failure
blocks the corresponding check. Findings without an available patch are
reported, not deemed safe. Review every such finding before a public launch.
A separate hosted-runner drill builds the actual Compose stack with disposable
credentials and database, checks a verified local TLS connection, redirect,
security headers, unauthenticated access, metrics authorization, cross-origin
request rejection, registration without SMTP, resource limits and the
application database role. It tears down only its own randomly named stack.
The drill is not a production certificate, a DNS test or external penetration
test. Production Caddy and app run read-only with capability restrictions;
database, app and proxy have bounded CPU, memory and process counts.

Remaining launch requirements include real host firewall/egress policy,
external rate limiting, secret rotation, encrypted off-site backups, real
domain/certificate/SMTP validation, image digest/dependency-lock review and
independent adversarial testing. Six-character password minimum is unchanged
at the project owner's request; stronger passwords should be encouraged.

### Validation evidence and container remediation

Local installed-dependency scan after the pip update: 28 packages, zero
known advisories reported. Bandit scanned 6,870 lines; 28 medium-confidence
medium-severity patterns remain (27 reviewed SQL patterns and one private
sandbox tmpfs path). No high-severity or high-confidence medium-severity
findings remained. Local unit-only checks passed 106 tests, with 142 database
tests skipped intentionally. Hosted run 51951649411 passed all 248 tests in
75.313 seconds (PostgreSQL plus pgvector), plus the dependency and extended QA
jobs. The initial image gates failed: Athena 1 fixable / 53 no-fix findings,
pgvector 38 / 86 and Caddy 21 / 1, counting package-advisory occurrences rather
than distinct CVEs. The HTTPS stack drill also found a static proxy IP collision.

Remediation in c6a42a3: reserve the app's own IP so the proxy address is not
dynamically allocated; upgrade Debian and Alpine base packages at build time;
update setuptools in the app image; rebuild gosu from its verified upstream
1.20 commit and Caddy from its verified upstream v2.11.9 commit with Go 1.27.5
and patched x/net and compress versions. Only the rebuilt final images are
scanned in the updated CI. These changes must pass the new infrastructure
and image jobs before deployment. No-fix advisories remain release-review
items independently of the automatic fixable-vulnerability gate.

### Final executable-code validation

GitHub Actions run [51952228155](https://github.com/Srujan-Sannakki/Athena/actions/runs/51952228155)
on executable-code commit `8848b85` passed all seven required jobs. The
on-demand live-model job was intentionally skipped. Full PostgreSQL/pgvector
checks passed all 248 tests in 85.731 seconds. Extended QA passed, including
restoration of all 31 synthetic fixture tables with matching fingerprints.
The Compose drill passed verified localhost HTTPS, security headers and
authorization checks, isolated services, memory/CPU/PID limits, restricted
database role and pgvector. It did not touch the local database or real
accounts. The app packaging tools were removed from the final image after
installing dependencies, eliminating the last fixable scanner finding.

| Final image | Fixable high/critical occurrences | No published fix |
|---|---:|---:|
| Athena app | 0 | 53 |
| PostgreSQL 17 / pgvector | 0 | 86 |
| Caddy | 0 | 1 |

Counts are package/advisory occurrences, not distinct CVEs. The database
scan includes one critical-rated advisory (CVE-2026-6653, libxml2).
[Debian's tracker](https://security-tracker.debian.org/tracker/CVE-2026-6653)
confirms its stable package is affected but treats the XML denial-of-service
issue as minor; no stable patch is published. PostgreSQL is internal-only,
the application binds input as parameters and Office XML is parsed outside
the database with DTDs/entities prohibited. Those controls reduce exposure,
not prove non-exploitability. Do not swap unstable Debian packages into
the stable production image just to silence a scanner. Caddy retains
CVE-2026-116587 in go-jose/v3, a CPU exhaustion issue in JWK parsing;
[the upstream advisory](https://github.com/advisories/GHSA-mgcc-cww5-fp2q)
has no v3 fix. The reference proxy uses only automatic HTTPS and reverse
proxying, not a user-facing JWK parsing endpoint. Both need continuing
review and patched upstream releases when available. A green fixable-only
gate does not mean every reported vulnerability is resolved.

No production launch or public-host security claim: review all remaining
unfixed advisories, select a hosting target, enforce firewall/egress and
shared rate limiting, confirm verified real TLS, configure monitoring and
encrypted offsite backups, and perform independent authorized penetration
testing before exposing the service to general public traffic.

## December 30 review of the December 26 deployment images

[Run 51977334766](https://github.com/Srujan-Sannakki/Athena/actions/runs/51977334766)
scanned commit f36cabb. The app, database and proxy had 53, 86 and 1 high/critical
package occurrences respectively, across 28 distinct advisories. No fixable findings
were reported in that run. This review covers those builds only. The new runner image
and any rebuilt images need their own scans.

[Reviewed occurrences](../deploy/image-review.json) records each package and image.
CI still prints every finding and blocks fixable, new or severity-changed high/critical
findings. This inventory does not confer a release waiver. Recheck the relevant
[Debian tracker](https://security-tracker.debian.org/tracker/) entries and image
digests before release. All 27 Debian entries still listed trixie as vulnerable at review.

| Component and CVE identifiers (2026 unless given) | Exposure assessment and follow-up |
|---|---|
| libxml2 6653, 74860, 86138, 86140, 86142, 86143, 86144 | Highest priority. The database contains the library, including critical [6653](https://security-tracker.debian.org/tracker/CVE-2026-6653). Keep the database private, restrict SQL roles and avoid XML processing of untrusted documents in PostgreSQL. Rebuild on stable security updates. Verify extensions and permitted XML paths on staging. |
| go-jose v3 116587 | The proxy uses static routing and TLS. No JWK processing endpoint is configured. [Upstream](https://github.com/advisories/GHSA-mgcc-cww5-fp2q) lists no v3 patch and a v4 fix. Track Caddy dependency migration and review any new auth plugins. |
| util-linux 76642, 78408, 78409, 78410 and acl 54369 | Mount, namespace and file permission operations. Keep job code out of the application container and avoid privileged helpers or host mounts. Review the database entrypoint separately. |
| dpkg 91094, GnuPG 24882, Perl 9538, ncurses 2025-69720, systemd 16742 | Source unpacking, TPM, archive, terminal and account utilities. No intended request path invokes these features. Minimize runtime packages and keep administrative tasks separate from uploaded files. |
| SQLite 119373, 119374, 119379, 119586, 154739, 154740 | System library in both images. Studio uses PostgreSQL. Keep migration offline and limited to trusted local backups. No SQL shell or SQLite import service should be exposed. |
| glibc 146838 | Character conversion affects shared runtime code. Use UTF-8, review legacy encodings and rebuild when patched. |
| Kerberos 137717, 144713, 144715 | Database image includes client libraries. No KDC or Kerberos authentication is configured by the reference deployment. Review before enabling GSS integration. |

The review is configuration-based. Confirm actual reachability, resource limits and
operator risk acceptance before public exposure. Do not infer immunity from a green scan.

The reviewed image inventory now expires on **2027-01-30 (UTC)**. CI blocks
high/critical findings without a published fix if the review is expired, if the
image scope/package/severity differs, or if no review exists. Refresh only after
a fresh scan and documented upstream review. The private Python runner has its
own image scope and no inherited exemptions: scan its actual digest and use
`python3 scripts/check-image-audit.py runner-results.json runner` before allowing
jobs on the production worker. No scanner result for the production runner
image has been recorded yet.


## December 31 follow-up: new SQLite finding

[Hosted run 52818662511](https://github.com/Srujan-Sannakki/Athena/actions/runs/52818662511)
reported CVE-2026-159452 in `libsqlite3-0 3.46.1-7+deb13u2` in the app and
database images (54 and 87 unfixed high/critical occurrences respectively;
zero fixable findings). [Debian's tracker](https://security-tracker.debian.org/tracker/CVE-2026-159452)
lists trixie as affected with no stable fix and SQLite 3.55.0-1 as fixed in
unstable/testing. The issue involves FTS5 queries against malformed indexes.
Studio uses PostgreSQL, not SQLite full-text search; the migration module
is now excluded from the production app build, remaining available for
trusted offline local migration. The database service is private and is
not a SQLite query service. Residual library risk remains, so review is
limited to the exact observed version, app/database scopes and existing
January 30 expiry; new versions, available fixes or other scopes fail CI.
Do not import untrusted SQLite files or install unstable OS packages just
to clear this gate. Rebuild with the stable security update when published.
This is a documented temporary review, not a vulnerability fix or a
public-launch security approval.
