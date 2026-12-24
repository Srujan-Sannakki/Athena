# Athena

**[Athena Studio](STUDIO.md)** adds a local workforce dashboard, task checkpoints and downloadable deliverables. Start with `bash start-studio.sh` and open http://127.0.0.1:8010/. Create a local email account there and keep the import option selected to bring over earlier Studio runs. See [story coverage](STORIES.md). The original workflow service remains available below.

Athena is a workflow engine for turning a request into a plan you can review, approve, and run. It gives you a record of the steps taken and the checks behind the result. When a check fails, Athena flags the run for review and withholds the output.

The longer-term goal is to coordinate people, AI agents, and tools in workflows that can recover from interruptions. A run should retain the approved plan, resume eligible work after a worker stops, and publish a single accepted result with evidence of what was checked.

## FastAPI and PostgreSQL on macOS

Run `bash start-mac.sh` from this folder with Python 3.11+, Homebrew and internet access. The script installs dependencies in .venv, installs PostgreSQL 17 through Homebrew when needed, creates a private socket-only database under .athena-pg, and starts FastAPI with a background worker. Open http://127.0.0.1:8000 and stop with Ctrl+C. The new database starts empty. Existing SQLite runs stay accessible through the original server below. Use one server at a time.

Set ATHENA_DATABASE_URL to a dedicated PostgreSQL connection string to use an existing server. To run the integration test, set ATHENA_TEST_DATABASE_URL to a separate disposable database and run `.venv/bin/python -m unittest discover -s tests -v`.

### Optional Gemini planning

Create a key for a **Free Tier** project in [Google AI Studio](https://aistudio.google.com/api-keys). Check the project tier before using the key. Athena cannot detect billing status. Google may use free-tier inputs and outputs for product improvement.

Run `bash start-mac.sh --gemini` and enter the key at the hidden prompt. You can also set GEMINI_API_KEY in your local environment. Athena uses Gemini 3.1 Flash-Lite through HTTPX and keeps the key on the server.

Upload `examples/orders.csv`, ask “How much revenue did each city generate?”, and select the Gemini checkbox before creating the plan. Only the goal and header names are sent as user data. Check the proposed columns before approving. Calculations stay local. The sample button and unchecked requests use local planning. A quota error stops planning without switching providers or automatically retrying.

## Original SQLite browser mode

From this folder, start the local page and a separate worker with one command.

```sh
python3 web_app.py
```

Open [Athena locally](http://127.0.0.1:8000). Choose **Use sample CSV** or upload your own file, review the plan, then choose **Approve plan**. To change how blank amounts are handled, choose a new rule and save the revision first. The page follows the run until it can show verified totals or a reason the result needs review.

The page uses the same local database as the terminal commands. Press Ctrl+C in the terminal to stop both the page and its worker. Use `--port` if port 8000 is already in use. This single-user interface listens on loopback and uses Python, HTML, CSS, and JavaScript without additional packages.

## Ask for totals using your own columns

Upload `examples/orders.csv` and enter **Sum revenue by city**. Review the selected columns and approve the plan. Expect Goa 14.75 and Pune 9.00 with one blank amount excluded. Use the upload control for custom requests. The sample button runs the original sales example.

The local planner supports grouped sums such as `sum revenue by city` and `total revenue per city`. It matches column names case-insensitively and rejects unsupported requests or ambiguous headers. Additional columns are allowed with a request. No model credentials are needed.

API clients can POST the raw UTF-8 CSV to `/api/runs` with `X-Athena-Request: 1`, URL-encoded `X-Athena-File` and `X-Athena-Goal` headers and a unique `Idempotency-Key`. Retrying the same goal, file name and bytes with the same key returns the existing run. Reusing it with changed input returns 409. The response's `request.group_by` names the column represented by the existing `region` field in each result row.

## Terminal workflows

Athena runs one local workflow in the terminal using only Python's standard library. You can try it interactively or save a run across sessions. It reads a CSV, asks for approval, totals amounts by region, and independently recalculates the totals and row counts before emitting the result. The included example gives you a result you can check by hand.

## Try it

From this folder, run:

```sh
python3 athena.py examples/sales.csv
```

Read the plan and enter `y` to approve. Athena emits `East,5.00` and `West,17.00` as CSV and reports three included rows and one excluded row. You can redirect standard output to save the CSV. The plan, prompt and check status go to standard error and stay visible in the terminal.

```sh
python3 athena.py examples/sales.csv > totals.csv
python3 athena.py examples/sales.csv --demo-bad-result
python3 -m unittest discover -s tests -v
```

The second command deliberately changes a total. Approve the demo to see Athena mark it as needing review and emit no result.

## Save and revisit a run

Each command opens the same SQLite database, stored locally as `.athena.sqlite3`. Start by submitting the sample and copy the `id` from the response.

```sh
python3 runs.py submit examples/sales.csv
```

Replace `RUN_ID` with that ID in the commands below. The first edit changes the blank-amount rule to reject the file. Approving version 1 then fails because version 2 is current. The next edit restores the exclusion rule as version 3.

```sh
python3 runs.py revise RUN_ID 1 --blanks reject
python3 runs.py approve RUN_ID 1
python3 runs.py revise RUN_ID 2 --blanks exclude
python3 runs.py approve RUN_ID 3
python3 runs.py execute RUN_ID
python3 runs.py show RUN_ID
```

`show` prints each plan version, the approval timestamp for the approved version, and the saved outcome. Athena stores a copy of the input at submission, so editing the original CSV later cannot change what the approved run reads. Use `--db PATH` before the command to select a different database.

## Run an approved job in a separate terminal

Submit and approve a new run in one terminal. In a second terminal opened in the same project folder, run:

```sh
python3 runs.py worker
```

The worker claims one available approved run, publishes its checked result, and exits. You can view the outcome and attempt count with `python3 runs.py show RUN_ID`.

A claim lasts 30 seconds by default. If a worker exits before publishing, the run becomes `ready_to_retry` after the claim expires. Run another worker to retry. Athena accepts a result only while its worker still holds the current unexpired claim. A worker that lost its claim may have done the calculation, but it cannot save an outcome.

The recovery test kills a separate process after it has claimed work, waits for expiry, and verifies that a replacement finishes the job. Add `--watch` to the worker command to keep it listening for more approved runs until you stop it. Claim renewal and PostgreSQL are future work.

## What to read first

- `examples/sales.csv` contains the four sample rows.
- `athena.py` reads and validates the CSV, displays the plan, waits for approval, calculates totals, and checks the result. The calculator uses integer cents. Verification uses decimal arithmetic and reads the same approved input bytes again.
- `runs.py` saves the input snapshot, versions, approval, and outcome in SQLite. It also manages claims and only accepts the current worker's result.
- `tests/test_runs.py` tests the saved workflow using a new Python process for every command.
- `tests/test_athena.py` covers approval, cancellation, verification failure, and input handling.

Inputs are UTF-8 CSV files up to 5 MiB. The header contains `region` and `amount`. Blank amounts are counted and excluded, and malformed amounts stop the run. The interactive demo keeps approval in the current invocation. Use the saved-run commands to keep the plan history, approval, and outcome.

## Modes in the FastAPI dashboard

Auto routes CSV files to Data Analysis and TXT files to Document. Choose either mode explicitly to require that file type. Research and Coding are planned.

Try uploading `examples/meeting.txt` with the request **Extract action items**. Review the three steps and approve. The local worker lists marked actions with their original source lines. The check covers exact quotations and line references. Unmarked prose is skipped, and a file without marked tasks goes to review. Gemini is optional for CSV planning and required for Research.

## Request a multi-step Gemini plan

Upload `examples/orders.csv`, select Gemini, and ask “Sum revenue by city, identify the highest and lowest totals, and give me the grand total.” Check the proposed tasks before approval. Expect Goa 14.75, Pune 9.00 and a grand total of 23.75.

Gemini selects the operations. The worker validates the saved dependencies, checks grouped sums against the CSV, and runs the requested local ranking and summary functions concurrently when both roles are requested. Ties include every matching group. A failed totals check blocks downstream work. The verification label covers grouped sums and row counts. The derived summaries run locally without further model calls.


### Gemini plan review

The web checkbox enables two separate calls to the same model. The Reviewer receives the goal, headers and validated Planner draft. It can agree, propose a replacement or ask for clarification. Athena checks the replacement against the same tool and column rules and stores both versions with a successful run. Review the final proposal before approval. Agreement does not guarantee correct interpretation. Failed reviews stop creation. API clients opt into review by adding `X-Athena-Review: consent` alongside Gemini consent.

## Agent Manager

Before approval, the dashboard shows which local roles will handle the plan.
For CSV, the Analyst checks totals before the selected Ranking and Summary roles
can read them. For notes, the Reader passes lines to the Extractor. The Verifier
receives both the lines and extracted actions. Intermediate results stay in memory
for that execution only. The final activity log records sources, attempts and status.

The manager allows four roles and two concurrent workers per execution. Only
timeouts and connection errors get one retry of the affected role. A rejected
check or exhausted retry blocks publication. A process crash may replay the whole
approved workflow after its lease expires. CSV and document workers run locally.
Gemini planning happens separately before approval and is never retried by the manager.

## Goal mode

Run `bash start-mac.sh --gemini`. Goal is the default when a key is present.
Enter the desired outcome and any constraints. One Gemini planning call proposes
tools and their dependencies. Review the exact queries and links before approval.
To change a plan, edit the goal and create a new one. Unsupported goals can
return a clarification prompt.

The planner can combine search, page reading, GitHub reading, writing, evidence-based
answers, review and link listing. Independent sources can run together. Plans
are limited to four steps and two additional model calls. Athena checks the saved
instructions before running them. Plain writing is labelled as unsourced.
Choose Auto for local CSV or TXT processing. Those tools retain their existing
file-specific workflows. Existing research plans retain their approved steps.

## Research tools

Start with `bash start-mac.sh --gemini` and select Research. Enter your question.
A proposed search sends its approved query to DuckDuckGo and reads up to four public results. Supply an HTTPS page to focus on its text, or a GitHub repository
root to consider the first 40,000 README characters and up to four candidate
files at one revision. For example, ask how to install a specific skill in Codex.
Choose public URLs without credentials or secret query parameters.

After approval Athena selects up to 120 passages by question relevance.
The planner can request a cited answer and an optional review.
Athena checks references against the supplied passages, copies excerpts locally,
and marks partial answers when it drops invalid references. Check interpretation
against the links. The app never executes downloaded code.

Search availability depends on DuckDuckGo's HTML results. Pages must be public,
IPv4-accessible HTTPS HTML or text. Login pages, JavaScript-only sites and PDFs
may not work. Only the first 80,000 characters of each parsed web page are
considered. No automatic retry after an interrupted research run.

## AI monitoring

Expand AI monitoring above New run to inspect the latest 100 Gemini requests
across this local workspace. Open it before creating or approving a run to see
live updates. Calls that finish between refreshes still appear in the history.
Highlighted rows belong to the selected run. A failed planning attempt may
have a call ID and run ID without a saved workflow. Success means a parsed
Gemini response. Validation or citation checks can still fail afterwards.

The backend writes metadata to athena_calls in separate transactions. No
API keys, prompts or response bodies are stored in that table. Calls with no
completion after three minutes display as unknown. History starts after upgrade.
The display assumes the free tier and also estimates standard text pricing
at $0.25 per million input and $1.50 per million output tokens including
reported thinking tokens. Missing usage and cache discounts are excluded.
See https://ai.google.dev/gemini-api/docs/pricing for current rates.

## Historical price analysis

Goal mode can select the prices tool for historical daily prices. Check the
Yahoo Finance ticker, exchange suffix and dates before approval. Only the
symbol and time range go to Yahoo Finance. A standalone prices step computes
changes, highs, lows, direction counts and maximum drawdown locally. An
approved answer step may send calculated summaries to Gemini. The first and
last months may be partial. Dates use the exchange timezone and exclude today.
Results use available closes, omit missing observations and do not measure
dividend-adjusted returns or predict future performance. Provider availability
and data coverage vary. Replan any old failed run to use the updated tools.

Search tries DuckDuckGo HTML followed by Lite when the first request fails or
returns no result links. Errors include the provider status when available.
