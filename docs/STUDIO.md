# Athena Studio

Start on macOS from the Athena directory with **bash start-studio.sh**. Open
[Studio](http://127.0.0.1:8010/). For a Gemini free-tier project use
**bash start-studio.sh --gemini**. For local-only tools use **bash start-studio.sh --offline**.
Stop the existing server before restarting on the same port. After dependencies are
installed the local file jobs work without network access. The older dashboard also
links to Studio at /studio/ when running the PostgreSQL launcher. Use one launcher
at a time.

## PostgreSQL storage

The macOS launchers use Homebrew PostgreSQL 17 and a private local socket in
`.athena-pg`. Studio stores its data in the `athena_studio` schema. The older
dashboard keeps its original tables. The signed-in Studio header identifies
the active database on desktop.

1. Finish or cancel active and paused jobs. Stop both launchers. Keep a backup
   of your Studio SQLite file and leave the original in the project folder.
2. Run `bash start-studio.sh`. The first local start imports the existing
   `.athena-studio.sqlite3` file into an empty Studio schema. The importer
   checks row counts in one transaction. It refuses to merge populated stores.
   A successful import is recorded so later starts skip it.
3. Sign in again. Check your history, downloads, saved items and schedules.
   Account credentials carry over. Browser sessions expire at migration.
   Scheduled work can resume when workers start.

The SQLite file stays intact. Running `bash start-studio.sh --sqlite`
opens that separate snapshot. Changes do not sync between stores. Avoid
running both copies of a scheduled job.

For an existing PostgreSQL server, export `ATHENA_DATABASE_URL` using a
private connection string. The database must exist and the role needs
schema creation rights. To import an existing SQLite file to that server,
run `.venv/bin/python -m studio.migrate` before starting Studio. External
connections never trigger an automatic import. Direct Python entry points
use SQLite when the database URL is unset. PostgreSQL connection failures
stop startup.

For password recovery with the macOS launcher running, use a second
terminal in the same folder and run
`PGHOST="$PWD/.athena-pg" PGPORT=55432 ATHENA_DATABASE_URL=dbname=postgres .venv/bin/python -m studio.accounts`.
For an external database export the same connection string used at startup.

## Account and access

Choose **Create account** on first use. Enter an email and a unique password of
12 to 256 characters. The email is a local username. Studio sends no email and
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
dark and light mode. Select **New objective** to design a run.

## First runs

- Select **New objective**, **Try a guided example**, **Plan objective**, **Create run**, and **Approve version 1**.
  Review the files after completion. The sample produces East 5.00 and West 17.00,
  with one excluded record. The workbook has totals and source records.
- Upload a UTF-8 TXT file with lines such as “Action: Mira will send the draft on Friday.”
  or “TODO: Send the draft | Owner: Mira | Due: Friday”. Likely actions in unmarked text include exact quotations and are labelled for review.
  An empty action list is blocked. Confirm inferred actions, owners and dates.
- Choose **Python + tests** with a model configured. The developer writes solution.py,
  the tester receives the source and writes test_solution.py, and the reviewer checks
  Python syntax. The files are untested. No generated code runs on the host.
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
| ATHENA_OPENAI_MODEL, ATHENA_CLAUDE_MODEL | Model identifiers for your accounts |
| ATHENA_DATABASE_URL | PostgreSQL connection string |
| ATHENA_STUDIO_DB | SQLite source or fallback path |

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

client.extract("report.pdf") returns a document's text to pass as source.

Run the tests with `.venv/bin/python -m unittest discover -s tests`.
See [coverage](STORIES.md) for story-level status and known gaps.
