# Athena Studio

Start on macOS from the Athena directory with **bash start-studio.sh**. Open
[Studio](http://127.0.0.1:8010/). For a Gemini free-tier project use
**bash start-studio.sh --gemini**. For local-only tools use **bash start-studio.sh --offline**.
Stop the existing server before restarting on the same port. After dependencies are
installed the local file jobs work without network access. The older dashboard also
links to Studio at /studio/ when running the PostgreSQL launcher. Use one launcher
at a time.

## PostgreSQL storage

PostgreSQL 17 with pgvector is the only runtime database. The macOS launcher
uses a private socket in `.athena-pg` and installs PostgreSQL and its matching
pgvector extension if required. If the Homebrew bottle lacks PostgreSQL 17 support,
the launcher builds a pinned upstream pgvector release against PostgreSQL 17
using its own pg_config. This requires Xcode Command Line Tools on macOS and
does not upgrade or recreate the database cluster. Studio data lives in `athena_studio`; the original
CSV terminal/browser workflow lives in `athena_legacy`. The older FastAPI dashboard
keeps its existing tables in the same PostgreSQL database.

### Migrate and verify an existing workspace

1. Finish or cancel active and paused Studio runs; stop all launchers and
   legacy workers. Keep the original SQLite files in place.
2. Run `bash start-studio.sh` (or use your usual model flags). The local launcher
   imports both old SQLite files only into empty destination schemas, keeping
   private consistent backups in `.athena-backups/`. It verifies every copied
   row, including byte contents, before committing. Existing import receipts
   prevent repeated imports; populated destinations without a receipt are never
   automatically merged.
3. Sign in again and check history, downloads, saved items and schedules. Login
   sessions, auth throttles and uncommitted planning drafts are deliberately
   not restored, but the old files remain available as backups.

For an existing PostgreSQL server, set `ATHENA_DATABASE_URL` to a private DSN.
The database must exist and provide pgvector. The application role needs schema
creation rights; ask the database administrator to install the vector extension
if the application role cannot. External connections never automatically import.
Run `.venv/bin/python -m studio.migrate` once before startup if migrating.

With the local PostgreSQL launcher running, audit both old sources without
modifying the destination:

```sh
PGHOST="$PWD/.athena-pg" PGPORT=55432 ATHENA_DATABASE_URL=dbname=postgres \
  .venv/bin/python -m studio.migrate --verify-only
```

The report compares source/target counts, exact matches, changed primary-key
records and missing records. A nonzero exit code calls for review; an evolved
or expired run may differ from its old snapshot without indicating a failed
historical import. Never overwrite a populated PostgreSQL workspace to resolve
a difference. Keep backups until the audit and your own history checks are
complete. SQLite is only read for migration and backup, never for live execution.

For password recovery with the macOS launcher running, use a second
terminal in the same folder and run
`PGHOST="$PWD/.athena-pg" PGPORT=55432 ATHENA_DATABASE_URL=dbname=postgres .venv/bin/python -m studio.accounts`.
For an external database export the same connection string used at startup.

## Account and access

Choose **Create account** on first use. Enter an email and a unique password of
6 to 256 characters. The email is a local username. Studio sends no email and
makes no claim about mailbox ownership. There is no Google sign-in. Each account
has a separate workspace. During registration, leave the import box checked to
move the old browser workspace into your new account. Register from the original
browser on the same host before clearing its cookies. A new account elsewhere
cannot retrieve an anonymous workspace.

Studio stores a salted scrypt password verifier and a digest of each session
token. Sign out to revoke the current session. Sessions expire after 24 hours.
For recovery, run `.venv/bin/python -m studio.accounts` in the Athena directory
on the host with the same database configuration. This resets the password and
revokes every session for that account. Anyone with access to your local database
can control it. Keep this app on a trusted computer. Open local registration
gives each account access to the installed tools and shared provider quotas.
Use team mode for an operator-managed list of members. Team mode disables
personal sign-in. The legacy dashboard has its own independent access rules.

## Command center

After sign-in, Studio opens the Command center. Counts and charts use retained
workspace runs, not demo data. Select a status card or search the run list to
find a run. The workspace overview refreshes every five seconds while visible.
Workspace health displays the configured database, execution switch, model
provider list and enabled tool count; it is not a live provider connectivity test.
Tool performance shows completed task records, not a benchmark score or model
quality measurement. The Agent directory lists enabled tool definitions, their
expected inputs and output type, with recorded task performance when available.

Open a run to inspect its dependency graph, progress, model call usage,
reserved budget, reported tokens and filterable execution log. The graph
links to each task card. Use the theme button in the header to switch between
dark and light mode. The **Studio guide** (question mark) opens contextual instructions
for the current page, including the active Library tab. Expand a topic or use
its Find action to focus the relevant control without starting work.
**Support** is available from the public welcome page, workspace navigation
and the Studio guide. Search help topics by account, workspace or developer
category, follow the relevant documentation, or open the repository's issue
tracker. Support is self-service: searches run in the browser and no support
chat, ticket delivery or model call occurs. For sensitive security reports,
follow the [private reporting policy](../SECURITY.md) instead of creating a
public issue.
Select **New objective** to design a run.

## First runs

- Select **New objective**, **Try a guided example**, **Plan objective**, **Create run**, and **Approve version 1**.
  Review the files after completion. The sample produces East 5.00 and West 17.00,
  with one excluded record. The workbook has totals and source records.
- Upload a UTF-8 TXT file with lines such as “Action: Mira will send the draft on Friday.”
  or “TODO: Send the draft | Owner: Mira | Due: Friday”. Likely actions in unmarked text include exact quotations and are labelled for review.
  An empty action list is blocked. Confirm inferred actions, owners and dates.
- Choose **Python + tests** with a model configured. The developer writes solution.py,
  the tester receives the source and writes test_solution.py. Static checks require an imported solution, discoverable unittest cases and assertions. Without the sandbox, the package step warns before approval and labels files untested. The runner also executes doctest examples in solution.py and reports their count separately, including when none are present. Static checks and passing model-written tests cannot establish correctness or adequate coverage. No generated code runs on the host.
- **AI-selected team** is the default. **Plan objective** and **Ask AI to plan**
  ask the selected model to interpret the goal and build a typed dependency graph
  from enabled tools. The server validates the proposal and can request one
  correction within the call and money limits. Guided starting points and
  **Build team** remain explicit alternatives, not automatic fallbacks.
- Attach CSV/TXT files if needed. Planning sees only the objective, file presence,
  column settings and supplied source arguments, not file contents. Select the
  allowed provider set in model settings; each AI task may choose a permitted
  provider. File-derived results may only feed a local model.
- Review the proposed roles, dependencies, model routes, reservations and
  exposure. Edit tasks if needed. Create the run and explicitly approve execution.
  The API uses zero-based task indexes.
- Click a graph node to focus its task. Inspect the stored output and check label.
  A branch inherits finished checkpoints whose tasks and ancestors did not change.
  Change the affected step to rerun its dependants. Inspections show intermediate
  drafts. Downloads include only finished runs, with the status of each file.
- Templates save objectives and instructions, excluding uploaded file data.
  Preferences are inserted explicitly. A scheduled run reuses the existing input
  snapshot. Weekly means seven days, anchored to the selected time. The server
  must run for execution. Missed intervals coalesce into a single run. Deleting
  or expiring the source run also removes its schedule.

## Research and review

- Under **Research sources**, enter one public HTTPS link or one ticker and two
  ISO dates per line. For example, `TCS.NS 2026-01-01 2026-12-24` requests
  historical closes. Choose **Collect evidence only** for a model-free run.
  Preview the exact sources before creating the run. A blank source list with
  evidence-only enabled uses web search. Network access is still required.
- If the planner needs clarification, answer in the question card and select
  **Continue planning**. The server persists the question, response, goal,
  reservation and permissions for up to 24 hours. Resume a saved proposal after
  reloading the tab. Abandoning a proposal does not refund model reservations.
- An agent may request clarification during execution. It blocks rather than
  guessing or automatically retrying. For a blocked run, choose **Propose AI
  recovery**, explain what is missing (if necessary), and set the total call and
  money limits. The model sees the previous plan and task status, not stored
  outputs or raw file bytes. Athena retains identical compatible checkpoints
  when the goal and dependencies are unchanged. Creating a recovery branch
  carries the previous reservations forward; fresh approval is required.
- Dynamic selection is limited to registered tools and supported provider
  adapters. Unsupported objectives are reported instead of silently replaced
  with a predefined workflow. Model judgment remains fallible; deterministic
  checks and source-ID validation do not establish correctness of every claim.
  Live provider acceptance must be tested with your own credentials.
- Open **Review queue** for pending, blocked, paused and scheduled work.
  Each external step has its own consent checkbox before approval. The SDK
  requires the reviewed zero-based external task indexes as the `external`
  argument of `control(run, "approve", external=[...])`. Consent covers the
  displayed action and any allowed retry. New versions require fresh approval.
- Enable notifications to receive status changes while Studio remains open.
  Keep the tab open. Background browser throttling can delay messages.
- Library shows historical averages by deliverable name. Previews use a tool’s
  observed average after three completed timed tasks from the same workspace.

## Limits and privacy

Run budget values in API requests are integer paise. The operator sets a maximum
number of calls, elapsed seconds and agents. Each provider call reserves an
administrator-configured **fixed allowance** in advance, including retries.
This is an estimate. It cannot cap an external provider invoice. Set conservative
amounts and enforce billing limits with your provider. Cloud model cost is
unknown until a positive per-call reservation or explicit free-tier confirmation
is configured. Local assumes zero. The time limit excludes paused time. Cancellation and
Stop all invalidate results but cannot recall requests already sent. A crashed
request can be charged again after its lease expires. Completed checkpoints
are reused. Keep this service bound to loopback. The bundled legacy server
has independent access rules and controls. Use standalone Studio for team settings.

| Setting | Meaning |
|---|---|
| ATHENA_DISABLED_TOOLS | Comma-separated tool IDs disabled at installation |
| ATHENA_MAX_PAISE | Upper bound on per-run budget, default 100000 |
| ATHENA_GEMINI_RESERVE_PAISE, ATHENA_OPENAI_RESERVE_PAISE, ATHENA_CLAUDE_RESERVE_PAISE | Fixed reservation per call |
| ATHENA_GEMINI_FREE_TIER, ATHENA_OPENAI_FREE_TIER, ATHENA_CLAUDE_FREE_TIER | Set to 1 only to explicitly confirm a free tier; positive reservations take precedence |
| GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY | Server-side provider secrets |
| ATHENA_KEYCHAIN | On macOS, comma-separated environment variable names to read from the login keychain under service Athena Studio, account equal to the variable name |
| ATHENA_LOCAL_MODEL | Installed Ollama model on 127.0.0.1 port 11434, default llama3.2 |
| ATHENA_LOCAL_READ_TIMEOUT | Local model read timeout in seconds (45 by default; operator may set 45–180 for slower CPUs). Cloud timeouts are unchanged. |
| ATHENA_OPENAI_MODEL, ATHENA_CLAUDE_MODEL | Model identifiers for your accounts |
| ATHENA_DATABASE_URL | PostgreSQL connection string |
| ATHENA_STUDIO_DB | Former Studio file path (migration only) |

Run records and files are local plaintext. Protect your disk. Sign in again after clearing cookies to reopen an account workspace. Stored
templates, preferences and branches are separate copies. Raw secrets do not
belong in goals, instructions or filenames. Masking covers common credentials,
email addresses and long digit strings. It is not a comprehensive PII detector.
Offline mode disables external models and network tools. Browser dictation may
use an external speech service. Avoid dictation for private work.

## Team deployment and extensions

For team use configure ATHENA_MEMBERS with a JSON object keyed by the SHA-256
hex digest of each independently generated 64-character random hex token.
Each value has workspace, name and role fields. Roles are viewer, operator,
approver and admin. Generate each token with Python secrets.token_hex(32)
and distribute privately. Sign in through Join workspace. Keep server secrets
and membership configuration out of the repository. Team sessions expire in
24 hours. TLS and access management are required before any non-local deployment.
Do not expose the legacy app to a network.

Integrations are declared in ATHENA_READ_TOOLS (JSON) or in a file named by
ATHENA_TOOLS_FILE. studio.sdk.read_tool builds one entry. An entry is a trusted,
administrator-chosen read-only HTTPS GET or POST endpoint, or an MCP tool over
HTTP (2025-06-18 or 2025-03-26, JSON or event-stream replies). It takes either one
string (input) or typed params, in which case the task instruction is a JSON
object. To list an MCP server's read-only tools as ready-made entries:

    .venv/bin/python -m studio.extensions discover https://example.com/mcp --credential MY_TOKEN

Only use services you control and have confirmed are read-only. Generic POST
registrations additionally require `ATHENA_ALLOW_READ_POST=1`. A server's
readOnlyHint is its own claim, not a guarantee. Registration changes invalidate previously approved integration tasks; make a new plan. Write actions and local (stdio) MCP servers are
not supported. Credentials are looked up by variable name. No arbitrary plugins
run in the web process.
Webhook tokens rotate on replacement and are revoked on template edits.
Use POST /studio-api/hook with X-Athena-Request set to 1, Authorization
set to Bearer followed by the token, and UTF-8 file contents in the body.
A trigger creates a pending run. No automated external action is authorized.

## Documents

Attach CSV, TXT, MD, PDF, XLSX or DOCX files up to 8 MiB. Athena extracts text
(up to 5 MiB) and shows a preview. Check it before you create the run. An Excel
sheet becomes CSV, so the sales report works on it. Scanned PDFs need OCR, which
is not included. Document questions use a configured local Ollama model to answer from the file. It
reads the passages closest to your objective and says how much that covered.
PDF support needs pypdf, listed in requirements.txt.

## Web research and repository analysis

A search task accepts up to four queries, one per line, and reads up to ten
pages, two per site. A page task reads up to eight HTTPS pages or PDFs. GitHub
repository analysis needs the repository URL in the objective. It reports
languages, layout, tests, CI, license, dependencies and recent commits, and reads
up to 16 files at one pinned commit. It does not audit every file. Anonymous
GitHub access allows 60 API requests an hour. ATHENA_GITHUB_TOKEN raises that.

## Running generated code

Execution is off by default. To enable it, install Docker, then:

    docker pull python:3.12-slim
    export ATHENA_SANDBOX=docker
    ./start-studio.sh

Python + tests then runs the tests. Each run uses a new container with no network,
no host files, a read-only root, an unprivileged user, 256 MiB of memory, one CPU,
64 processes, up to 64 KiB per output stream and a 30 second execution/transfer limit (ATHENA_SANDBOX_SECONDS).
Only the standard library is available. There is no fallback to the host. A
failing test blocks the run; use recovery to replan. A pass means the container reported that model-written tests passed; the code
controls its output, so neither the report nor correctness is independently verified. Containers share the host
kernel, so this is not a boundary for deliberately hostile code on a shared server.
ATHENA_SANDBOX_IMAGE selects another local image.

## Workspace memory

Agents have two kinds of memory. Recalling and retaining long-term memory are opt-in for each new objective.

**Inside a run.** A model task receives short findings from every earlier agent it
builds on, not only its direct inputs. Agents on separate branches do not see each
other's work.

**Across runs.** Finished runs with Remember the result ticked keep their final
documents as short passages for 180 days (ATHENA_MEMORY_DAYS). Notes you add in the
Library stay until you forget them. With Use relevant workspace memory ticked, Athena
picks up to six matches for your objective. The run page lists them before approval,
and Leave out removes one. Everyone in a team workspace shares its memory.

Semantic search needs a local embedding model:

    ollama pull nomic-embed-text

Memories are indexed in the background. Without the model, search uses keywords.
PostgreSQL with pgvector runs all semantic similarity search in the database.
The extension is required; install it for your PostgreSQL server version before
starting Studio. Without the local embedding model, keyword search still works.
ATHENA_EMBED_MODEL selects another Ollama model, and
ATHENA_MEMORY_SIMILARITY (default 0.6) sets how close a match must be.

What to know about privacy:

- Text is embedded on this machine only. A cloud model still receives the memories
  listed on the run page when you approve a run that uses one.
- Results derived from an uploaded file, and notes marked Private, are used only when
  every allowed model is local. The planner never receives them. Known Ollama cloud
  aliases are rejected for local chat and embeddings; configure genuinely local models.
- Memory is background, not evidence. It can be wrong or out of date, and text learned
  from a website could contain instructions. Models are told to treat it as untrusted.
- Forgetting a memory does not change runs that already copied it. Deleting a run
  forgets what it taught. Rating a run 1 or 2 stops its results from being recalled.
- API, webhook and scheduled runs remember only when the request sets remember to true.

## Model performance and selection

Athena records the outcome, retries, time and tokens of each model task for a year,
without its text. Time and tokens describe the final attempt; the cost includes all
reserved attempts. The score combines accepted results (70%) with your ratings (30%).
Accepted means the output passed Athena's checks, not that it was correct. Code that
fails its sandbox tests counts against the model that wrote it.

Compare models runs the same writing task once per allowed provider. Rate each draft
with Rate this output. With Prefer the allowed model with the best measured results
ticked, Athena assigns another model only after five recorded tasks of that type and a
clearly higher score. It chooses only among providers you allowed, shows the reason,
and the choice is part of the plan you approve. File-derived tasks stay local.

## Independent review and automatic correction

Have an independent reviewer check the final draft adds a review task after each final
draft. A second model compares the draft with the objective and the source passages. If
you allow several providers, the reviewer uses a different one from the author. With one
provider, it is a separate call to the same model, and the result says so. Athena also
compares cited figures with their passages and rejects links that no source contains.
A review lowers the risk of errors. It does not prove a draft is right.

When a review or sandbox test fails, Automatic corrections returns the result to its
author with the reasons, up to the number you choose. It uses only the tools, providers
and call limit you approved. Tests stay fixed while code is repaired. A test suite that
still passes when every function is emptied is rejected and rewritten.

If corrections run out, the run is blocked. You can read the draft and accept it anyway,
or recover with a new plan. If a run is blocked by a failed result, prepare a new plan
asks the planner once and puts the proposal in the Review queue. It never starts by
itself.

## Security

**Instructions hidden in sources.** Web pages, repositories, integrations and documents
are screened before a model reads them. Passages that look like commands to an AI are
withheld and counted in the task result. Hidden page text and invisible characters are
removed, remote images and scripts are stripped from drafts, and flagged text is not
remembered. The screening uses English patterns and will miss some attacks. An article
about prompt injection may lose passages. The stronger protection is that models cannot
call tools and external requests need your approval.

**Sensitive data.** Before a cloud model sees text, Athena masks keys, tokens and
passwords, PAN, GSTIN, Aadhaar, UPI IDs, US social security numbers, cards, emails and
phone numbers. The plan lists what was found in the objective. A search, link or
integration call that contains a credential, card or government ID is refused. Names,
addresses and unusual formats are not recognised. Uploaded files are not encrypted by
Athena: use disk encryption.

**Workspace rules.** An admin can set each tool to Allow, Ask or Block, limit which
websites are read, and set monthly spending and token limits, in the Library. Rules apply
to running work too. Website rules cover search and page tasks. Use Block for GitHub,
prices and integrations.

**Sandbox.** ATHENA_SANDBOX_RUNTIME selects another container runtime, such as runsc for
gVisor, which isolates untrusted code better than the default.

## Tokens and cost

Every model call is logged without its text, including planning and failed calls: input
and output tokens, reservation, time and cost. Set your provider's current prices in
paise per million tokens to see costs:

    export ATHENA_GEMINI_INPUT_PAISE_PER_MILLION=...
    export ATHENA_GEMINI_OUTPUT_PAISE_PER_MILLION=...

The same names work for OPENAI and CLAUDE. With prices set, the known cost replaces the
reservation after each call, rounded up to whole paise, so unused budget becomes
available again. Without them, calls count at their reservation. Your provider's invoice
is the authority: taxes, discounts and failed calls may differ.

## Python SDK

From the repository root with Studio running, the following signs in to your existing account. A team token can instead be passed to Athena.

```python
from studio.sdk import Athena
from pathlib import Path

from getpass import getpass
client = Athena("http://127.0.0.1:8010", email=input("Email: "), password=getpass())
run = client.create("List actions", flow="notes", provider="Local",
                    source="TODO: Prepare slides")
print(run["plan"])
if input("Approve this plan? [y/N] ").lower() == "y":
    client.control(run, "approve")
    result = client.wait(run["id"])
    if result["state"] == "finished":
        Path("actions.zip").write_bytes(client.download(run["id"]))
client.close()
```

client.remember("Style", "Use British English."), client.recall("style") and client.performance() use workspace memory. client.extract("report.pdf") returns a document's text to pass as source.

Run the tests with `.venv/bin/python -m unittest discover -s tests`.
See [coverage](STORIES.md) for story-level status and known gaps.

## Phase 5: product readiness

All account, marketplace, notification and webhook state is stored in PostgreSQL.
The SQLite files remain read-only migration sources/backups, not runtime databases.

### Optional Google sign-in and verified email

For local setup, create a Google web OAuth client in
[Google Auth Platform](https://console.cloud.google.com/auth/clients). Configure
the Branding and Audience pages (External for personal Gmail, add your account
as a test user when applicable), then create a **Web application** client.
For the default Studio address, enter the exact authorized redirect URI
`http://127.0.0.1:8010/studio-api/google/callback`. If you use a different
loopback origin or port, register that exact URI instead. Sign in from the same
origin so the browser's OAuth cookie reaches the callback.

Run `bash start-studio.sh --configure-auth` to enter the Google client ID and
client secret, and configure SMTP if desired. The setup writes a private
Git-ignored `.env.auth.json` file; restart Studio normally to load it. Check
configuration without revealing secrets using
`python3 scripts/configure_auth.py --check`. Environment variables override
the local file. In production, set the corresponding variables in the ignored
`deploy/production.env` instead. Never commit or send credentials in chat.

The login uses a short-lived,
single-use state bound to the browser, PKCE and Google's HTTPS userinfo endpoint.
The stable Google subject identifies the account. An existing password account
with the same email is **not** automatically linked; use the existing password
login, then select Link Google account in Profile settings and re-enter your password.
Google-only accounts have no usable initial password. Verified Gmail addresses
are automatically marked verified; other Google email addresses still need
mailbox verification when required. Only the matching stored email can be
marked verified by Google.

Configure `ATHENA_SMTP_HOST`, `ATHENA_SMTP_PORT`, `ATHENA_SMTP_FROM`,
`ATHENA_SMTP_USER`, `ATHENA_SMTP_PASSWORD` and `ATHENA_PUBLIC_ORIGIN` for
mailbox verification and recovery. SMTP always uses TLS (STARTTLS by default;
set `ATHENA_SMTP_MODE=ssl` for implicit TLS). For local testing with a Gmail
sender, use `smtp.gmail.com`, STARTTLS on port 587, your sender email as the
username, and a Google [app password](https://support.google.com/accounts/answer/185833)
if your account supports it. For production, use a dedicated transactional mail
provider and HTTPS origin.

When mail is configured, new local password accounts require at least 6 characters
(15 in production, where common passwords are also refused), receive a six-digit verification code automatically and cannot access workspace APIs
until verified. Enter the code in the pending verification screen. Codes expire
after 10 minutes, are single-use, allow five incorrect attempts, and can be
resent after 30 seconds. A resend replaces the old code. Previously sent
verification links no longer redeem; sign in and request a code instead.
The pending screen offers resend and sign-out. Existing accounts are not locked
out; open Profile settings beside your avatar to verify or link Google.
Without SMTP, local development retains offline password registration; in
production password registration is unavailable without verification email.
Password recovery is available only
for verified mailboxes, consumes a single-use 30-minute link, applies the same
new-password policy as registration, and revokes existing sessions. Existing
short passwords remain accepted for sign-in and sensitive account confirmations. CLI reset remains
available for the local operator.

### Delete a personal account

In Profile settings → Danger zone, choose **Delete account** and type
`DELETE`. Confirm with your current password or the linked Google identity.
Pending-verification accounts can also delete themselves from the verification
screen. Deletion revokes every session, OAuth link and webhook; removes saved
runs, results, memories, templates, planning sessions, schedules, usage records
and notification settings from the active Studio PostgreSQL database; and signs
the user out. It cannot be undone. Team workspaces are managed separately.
Exports, retained migration backups and external provider data are not
retroactively removed. Previously claimed work may finish externally but cannot
publish to a deleted account. Apply a backup retention policy before deployment.

To change the outgoing sender, rerun `bash start-studio.sh --configure-auth`,
skip Google configuration, and enter the new SMTP host, sender, username and
credential. Restart Studio. For deployed installations, change the SMTP
environment variables in the production secret configuration instead.

### Marketplace, events and notifications

Library offers curated, declarative team kits and standalone tools. Installation saves a template in
the current workspace, without overwriting customizations or granting additional
tool permissions. No third-party executable packages are downloaded. Tools remain
subject to the workspace policy and approval flow.

A template webhook accepts UTF-8 source content and a bearer token. Include
`X-Athena-Request: 1` and an `Idempotency-Key` unique to the event; repeat it on
retries for up to 30 days. A changed body under the same key is rejected. Every
webhook run enters pending approval. Rotate/revoke the token in Library. With
no key the legacy behavior is preserved (each call creates a new run).

Verified users can opt in to terminal run email notifications. A PostgreSQL
outbox retains bounded retry state across restarts. Only run IDs and states are
sent, not source content or results. SMTP delivery is at-least-once; a crash
after SMTP accepts a message but before the state is saved can cause a duplicate.
Disable notifications to cancel queued notices. Monthly token/spending limits
are checked before dispatch; actual provider usage can exceed a reservation.
These are dispatch limits, not guarantees about external provider invoices. A pending usage reservation survives worker interruption and counts conservatively against the monthly spending total.

### Production

See [Production deployment](DEPLOYMENT.md) for the HTTPS, PostgreSQL/pgvector
container configuration, required secrets, backups, and release checks.

## Connect coding tools (MCP)

Open **Integrations** as a workspace administrator, name the client and select the
permissions it needs. By default a key can only propose work and read the
non-private results of its own runs. Recall and saving workspace memory are
separate opt-ins. To permit direct model reviews or AI-selected planning,
select a configured provider; reviews also require the Direct review permission.
These direct model calls happen without a separate run approval, count against
usage limits and are subject to workspace rules. Guided proposals never execute
until a person approves them in Studio.

Copy the connection key once. Store it privately, not in a prompt, source file,
screenshot or shared shell history. Keys expire after 180 days and can be
revoked from Integrations. Revocation removes access to connected runs but does
not cancel previously approved work or calls already dispatched. Private
file-derived work and private memory are never returned by the connector;
known credential patterns are masked as an additional precaution. Redaction
is not a guarantee, and the connected client may send returned information to
its own model.

On the machine running the coding client, from the Athena repository:

```sh
bash scripts/connect.sh codex
bash scripts/connect.sh claude
```

Use only the command for the client you have installed. The helper prompts for
the Studio address and key if needed, then registers the local MCP server.
For another stdio MCP client, run `python3 integrations/athena/server.py connect`
from this repository, and configure Python 3 with the absolute path to
`integrations/athena/server.py` as its argument. Credentials are stored in
`~/.config/athena/connection.json` with owner-only permissions on POSIX.
The setup helper uses separate `codex.json` and `claude.json` credential files
in the same directory. Generic clients can opt into a separate file using
`ATHENA_CONNECTION_FILE`.
Use HTTPS for remote Athena instances. Do not expose an HTTP endpoint publicly.
The bridge exposes plan, runs, status, result, recall, remember and review; it
cannot approve, edit rules or access unrelated runs. Review URLs open the run
in the authenticated Studio. Per-key request limits are process-local; monthly
cost reservation is serialized in PostgreSQL. Token caps use recorded usage
and restrict concurrent calls when configured; an individual in-flight
response can still exceed the remaining tokens, and unknown provider prices
remain estimates.

Verify the saved connection with
`python3 integrations/athena/server.py check codex` (or `claude`; omit the
client name for a generic connector). The MCP connector's protocol and
security boundary have automated tests in `tests/test_connect.py`; live client
installation and provider access require your own credentials and clients.
