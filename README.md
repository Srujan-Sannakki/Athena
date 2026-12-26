<p align="center">
  <img src="docs/assets/athena-banner.png" width="100%" alt="ATHENA — Your goal. Your team. Your control. A Greek goddess sculpture against a purple network of connected nodes.">
</p>

<h3 align="center">Your goal. Your team. Your control.</h3>

<p align="center">
  An open-source, goal-driven AI orchestration workspace.<br>
  Turn a goal into an inspectable team, approve the work, and follow verified results and reviewable drafts.
</p>

<p align="center">
  <a href="#run-your-first-task"><img alt="Get started" src="https://img.shields.io/badge/GET_STARTED-Quick_start-315ce4?style=for-the-badge"></a>
  <a href="#interactive-walkthrough"><img alt="Explore an example run" src="https://img.shields.io/badge/EXPLORE-Example_run-087f78?style=for-the-badge"></a>
  <a href="#how-a-run-works"><img alt="Understand the architecture" src="https://img.shields.io/badge/UNDERSTAND-Architecture-7355c7?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="https://github.com/Srujan-Sannakki/Athena/actions/workflows/checks.yml"><img alt="Athena checks" src="https://github.com/Srujan-Sannakki/Athena/actions/workflows/checks.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/License-MIT-22a06b"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776ab?logo=python&logoColor=white">
  <img alt="API FastAPI" src="https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white">
  <a href="docs/STUDIO.md#postgresql-storage"><img alt="PostgreSQL storage" src="https://img.shields.io/badge/Storage-PostgreSQL-4169e1?logo=postgresql&logoColor=white"></a>
  <a href="docs/STUDIO.md#limits-and-privacy"><img alt="Gemini provider" src="https://img.shields.io/badge/AI-Gemini-4285f4?logo=googlegemini&logoColor=white"></a>
  <a href="docs/STORIES.md"><img alt="Phase 1 implemented; active development" src="https://img.shields.io/badge/Status-Active_development-7355c7"></a>
</p>

<p align="center">
  <a href="#choose-a-starting-point">Use cases</a> ·
  <a href="#capabilities">Capabilities</a> ·
  <a href="#explore-the-repository">Source code</a> ·
  <a href="docs/STUDIO.md#python-sdk">Python SDK</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="docs/STORIES.md">Roadmap</a>
</p>

---

## Meet Athena

Athena is a local AI orchestration workspace for people who want to coordinate agents and tools without giving up control of the work. Instead of building a separate workflow for every objective, describe what you need, let a configured model propose a compatible team, and review the plan before anything runs.

- **Plan dynamically.** Select agents, registered tools, dependencies and permitted model providers according to the goal. Ask for clarification when information is missing.
- **Keep control.** Review each proposed task, data exposure and budget reservation before approving its version.
- **Recover safely.** Inspect failures, propose a revised plan and reuse compatible completed checkpoints after a new approval.
- **Check the result.** Preserve task records, source references and deterministic verification where the tool supports it. Unverified AI interpretations remain reviewable drafts.

Athena is in active development. Phases 1–5 have local implementation paths; release acceptance is still in progress. It is not a general-purpose autonomous execution sandbox or a hardened hosted service. See [supported capabilities](#capabilities) and the [roadmap and known gaps](docs/STORIES.md).

| **For someone trying Athena** | **For someone building with Athena** |
| :--- | :--- |
| [Start the workspace →](#run-your-first-task) | [Trace the execution engine →](#how-a-run-works) |
| [Open the example walkthrough →](#interactive-walkthrough) | [Connect a tool →](docs/STUDIO.md#team-deployment-and-extensions) |
| [Discover what you can ask →](#choose-a-starting-point) | [Use the Python client →](docs/STUDIO.md#python-sdk) |
| [Review what's implemented →](docs/STORIES.md) | [Contribute to the project →](CONTRIBUTING.md) |

## Run your first task

Start with Python 3.11 or newer and Bash (macOS or Linux; Windows users can use WSL). Athena uses PostgreSQL with pgvector as its only persistent database. The macOS launcher installs the required dependencies; on other systems configure a PostgreSQL server with pgvector. The local example requires no model account or API key.

> Already have an Athena workspace? Read the [PostgreSQL migration guide](docs/STUDIO.md#postgresql-storage) before upgrading.

```bash
git clone https://github.com/Srujan-Sannakki/Athena.git
cd Athena
bash start-studio.sh --offline
```

**[Open Athena Studio ↗](http://127.0.0.1:8010/)** after the server starts.

1. Create a local account.
2. In Command center, select **New objective** → **Try a guided example** → **Plan objective**.
3. Inspect the team, then select **Create run** → **Approve version 1**.
4. Open **Deliverables** after the five tasks finish.

No AI key is needed for this local example. Expand the options below for other configurations.

<details>
<summary><b>Connect Gemini — use live AI planning</b></summary>

Stop the existing server with Ctrl+C.

```bash
bash start-studio.sh --gemini
```

Enter your own Gemini API key when prompted. The key is hidden as you type. Choose **AI-selected team** and enter your objective. Select **Plan objective** to request a model-generated plan. If Athena asks a question, answer it to resume planning. Review the proposed tools, dependencies, model routes, permissions and reservations before creating and approving the run. Free-tier quotas and data handling are subject to Google's terms.

[Model and budget configuration →](docs/STUDIO.md#limits-and-privacy)

</details>

<details>
<summary><b>Configure PostgreSQL</b></summary>

| Storage | Launch |
| --- | --- |
| PostgreSQL on macOS (Homebrew PostgreSQL 17) | `bash start-studio.sh --gemini` or `bash start-studio.sh --offline` |
| Existing PostgreSQL server | Set `ATHENA_DATABASE_URL`, then run `bash start-studio.sh` |

SQLite is no longer a runtime option. The local launcher imports the old Studio and CSV databases only into empty PostgreSQL schemas, keeps backups, and verifies the copied rows. Follow the [migration instructions](docs/STUDIO.md#postgresql-storage) if you have existing data.

</details>

<details>
<summary><b>Accounts, access and the original dashboard</b></summary>

Studio supports local email-and-password accounts. Email is used as a local username, without mailbox verification. Google sign-in is not currently implemented.

- [Account registration, recovery and sessions](docs/STUDIO.md#account-and-access)
- [Operator-managed team access](docs/STUDIO.md#team-deployment-and-extensions)
- [Original dashboard and command-line interface](docs/legacy.md)

The original dashboard can be launched separately with `bash start-mac.sh` on port 8000. Keep the service bound to loopback and use one launcher at a time.

</details>

## Command center

Studio opens to a workspace overview backed by your saved runs. Monitor active
work, pending reviews and completed runs, search by objective, inspect task
performance, and explore the enabled tool catalog in Agent directory. Select an
individual run to view its dependency graph, budget reservations, recorded
token usage, task checkpoints and execution log. Dark and light themes are
available in the header.

[Studio guide →](docs/STUDIO.md#command-center)

## Interactive walkthrough

**Follow a real supported workflow without leaving GitHub.** Click each stage to reveal the sample inputs, the agent team, the expected outputs or the verification checks. To execute it yourself, use the guided example in Studio.

<details open>
<summary><b>01 · Objective — describe the result</b></summary>

> Calculate sales by region, find missing amounts, and prepare a checked report.

The bundled [sales.csv](examples/sales.csv) contains:

| Region | Amount |
| --- | ---: |
| West | 10 |
| East | 5 |
| West | 7 |
| East | |

The final amount is missing, not zero. Athena should report the exclusion.

</details>

<details>
<summary><b>02 · Plan — see the team and its dependencies</b></summary>

```mermaid
flowchart TD
    V["Validate records"] --> T["Calculate regional totals"]
    V --> A["Detect missing and unusual values"]
    T --> R["Prepare report"]
    A --> R
    R --> C["Recompute and compare"]
```

The analysis and anomaly tools can run concurrently. Both must finish before the reporting tool runs. Studio shows dependencies, permitted tools and estimated reservations before execution.

[Follow this example through the source code →](docs/architecture.md#the-guided-example)

</details>

<details>
<summary><b>03 · Approval — confirm exactly what will run</b></summary>

Review the tasks and their inputs. Select **Approve version 1** to release eligible work. The approved version cannot be silently changed. External steps require separate consent for each task; this guided run needs no external tool.

[Approval and review controls →](docs/STUDIO.md#research-and-review)

</details>

<details>
<summary><b>04 · Deliverables — reveal the expected result</b></summary>

| Region | Verified total |
| --- | ---: |
| East | 5.00 |
| West | 17.00 |
| **Grand total** | **22.00** |

Three rows are included and one is excluded. Open `totals.csv` to check the group totals and `records.csv` to inspect the excluded record. The grand total above is a cross-check calculated from the group totals, not a promise of a separate output field.

[Try another input →](examples/README.md)

</details>

<details>
<summary><b>05 · Verification — what happens when something goes wrong?</b></summary>

Athena recomputes the sample's numerical result. If a verification check fails, inspect the blocked step and branch from the original run. Completed checkpoints may be reused when their dependencies remain unchanged.

Verification depends on the tool. Exact numerical checks are different from reviewing AI-generated text or confirming that Python is syntactically valid.

[Read the verification and recovery architecture →](docs/architecture.md#limits)

</details>

## Choose a starting point

Examples illustrate the available tools; they are not the only goals users can enter. The planner works within the capabilities registered in the Studio tool catalog.

<details>
<summary><b>Data analysis</b> — CSV, grouped totals and anomalies</summary>

**Example goal:** Sum revenue by city and tell me which rows were skipped.

Attach [orders.csv](examples/orders.csv). Choose `City` as the group column and `Revenue` as the amount column. Select the applicable unit. Expect Goa 14.75 and Pune 9.00, with one missing amount.

[Step-by-step data example →](examples/README.md#orders-by-city)

</details>

<details>
<summary><b>Meeting notes</b> — turn marked tasks into follow-ups</summary>

**Example goal:** List the marked action items and point me to the source lines.

Attach [meeting.txt](examples/meeting.txt). Inspect the extracted tasks and source lines, and check any inferred owners or due dates.

[Meeting example →](examples/README.md#meeting-follow-ups)

</details>

<details>
<summary><b>Web and repository research</b> — collect evidence for a question</summary>

**Example goal:** Explain how this public project works and show me the sources.

Use the network-enabled workspace and supply a public repository or website when useful. The research tools can collect public evidence; a configured model can draft a cited answer. A matched source passage is not a guarantee that every interpretation is correct.

[Public repository example →](examples/README.md#read-a-public-repository) · [Research guide →](docs/STUDIO.md#research-and-review)

</details>

<details>
<summary><b>Software development</b> — draft Python modules and tests</summary>

**Example goal:** Write a Python function and tests for its edge cases.

Use the Python + tests option with a configured model. The developer and tester produce source and test files; the reviewer checks their syntax. Generated code is **not executed** on the host. It runs only if you enable the [container sandbox](docs/STUDIO.md#running-generated-code). Review it and run it yourself in a suitable isolated environment.

[Development workflow →](docs/STUDIO.md#first-runs)

</details>

<details>
<summary><b>Build a custom team</b> — choose tools and connect their work</summary>

Describe your goal, then choose **Ask AI to plan** for a model-generated proposal or **Build team** for manual task selection. Connect earlier task outputs to compatible inputs and inspect all proposed actions before approving.

Custom integrations include operator-configured read-only HTTPS GET or limited JSON MCP endpoints. Coding clients can connect through separate scoped, revocable keys in Studio’s Integrations page. See [MCP coding tool setup](docs/STUDIO.md#connect-coding-tools-mcp).

[Custom tools and extensions →](docs/STUDIO.md#team-deployment-and-extensions)

</details>

## How a run works

```mermaid
flowchart TD
    A["User objective"] --> P["Goal-driven orchestrator"]
    P --> I{"Enough information?"}
    I -->|Clarify| U["User answer"]
    U --> P
    I -->|Yes| V["Validate team and dependencies"]
    V --> G{"Human approval"}
    G -->|Revise| P
    G -->|Approve| Q["Durable task queue"]
    Q --> W["Workers and registered tools"]
    W --> C{"Tool-specific result checks"}
    C -->|Blocked| B["Inspect or propose recovery"]
    B --> P
    C -->|Complete| D["Deliverables, check status and audit trail"]
    Q -.-> S[("PostgreSQL + pgvector")]
    W -.-> S
    C -.-> S
```

The orchestrator proposes work; the execution engine enforces permissions, version approval, dependencies and configured reservations. The model cannot grant itself new tools or permissions.

<details>
<summary><b>Architecture layers — follow a request to the database</b></summary>

| Layer | Implementation |
| --- | --- |
| Workspace | [Studio interface](web/studio/) |
| Accounts and permissions | [Accounts](studio/accounts.py) · [Access](studio/access.py) |
| HTTP API | [FastAPI routes](studio/api.py) |
| Orchestration | [Goal planner](studio/orchestrator.py) · [Execution engine](studio/engine.py) · [Tool catalog](studio/tools.py) |
| Model providers | [Model adapters](studio/models.py) |
| Research | [Research](core/research.py) · [Web sources](core/web_sources.py) |
| Persistence | [Storage](studio/storage.py) · [Migration](studio/migrate.py) |
| Client integration | [Python SDK](studio/sdk.py) · [Extensions](studio/extensions.py) |

[Full architecture documentation →](docs/architecture.md)

</details>

## Capabilities

Expand a group to see what is available and where its limits are. For full engineering status, see the [user story coverage matrix](docs/STORIES.md).

<details>
<summary><b>Agent orchestration and control</b></summary>

- Workspace memory with local semantic search, shared agent notes and [measured model selection](docs/STUDIO.md#model-performance-and-selection).
- Goal-driven planning, persistent clarification and per-task model selection; guided and manual alternatives.
- Dependency graphs, parallel task execution and typed handoffs.
- AI-proposed recovery for blocked runs with compatible checkpoint reuse and new approval.
- Approval, pause, resume, cancellation and blocker inspection.
- Branching, partial reruns and event replay.

Planner coverage depends on the available tools; arbitrary tool creation and arbitrary code execution are not supported.

</details>

<details>
<summary><b>Reliability, evidence and observability</b></summary>

- Durable checkpoints, leases, recovery and fencing of stale worker results.
- Source-linked research passages and deterministic numerical checks where supported.
- Intermediate results, attempt history and a review queue.
- Downloadable deliverables with status and check information.

AI interpretations remain drafts where they cannot be deterministically checked.

</details>

<details>
<summary><b>Models, storage and budgets</b></summary>

| Component | Implementation |
| --- | --- |
| Gemini | Configurable API adapter |
| Ollama | Local model adapter |
| OpenAI and Anthropic | Optional adapters with configured reservations |
| PostgreSQL | Studio storage via the PostgreSQL launcher or connection URL |
| pgvector | Semantic memory retrieval in PostgreSQL |

Provider credentials and live compatibility must be validated in the user's environment. The budget tracks configured reservations, not a guaranteed external invoice limit.

</details>

<details>
<summary><b>Workspace automation and access</b></summary>

- Local email accounts, password recovery and workspace isolation.
- Team roles, comments and operator-managed membership.
- Saved templates, explicit preferences and snapshot-based scheduled runs.
- Authenticated webhook triggers and limited read-only extensions.

This is primarily a local workspace. Remote deployment needs appropriate hardening; broad autonomous outbound actions are not available.

</details>

## Explore the repository

| Directory | Purpose |
| --- | --- |
| [studio/](studio/) | API, persistence, agent engine, tools, adapters and SDK |
| [core/](core/) | Planning, orchestration, monitoring and research modules |
| [web/studio/](web/studio/) | Workspace interface and artwork |
| [examples/](examples/) | Sample inputs and expected results |
| [docs/](docs/README.md) | Setup, architecture and integration guides |
| [scripts/](scripts/) | Launch and validation utilities |
| [tests/](tests/) | Automated regression tests |

<details>
<summary><b>Run the project checks</b></summary>

The public-release CI run passed **116 automated tests**, including PostgreSQL integration, concurrent task claiming and storage migration. The live CI badge above reports the latest result. AI workflow tests use controlled model responses; these do not guarantee live-provider availability or output quality.

With Python and Node.js installed, from the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
bash scripts/check.sh
```

PostgreSQL integration tests require a reachable test database configured with `ATHENA_TEST_DATABASE_URL`. GitHub Actions provisions PostgreSQL 17 automatically. The standard local run skips tests that need this database when it is not configured.

[GitHub Actions history](https://github.com/Srujan-Sannakki/Athena/actions) · [Contributing guide](CONTRIBUTING.md)

</details>

<details>
<summary><b>Integrate Athena from Python</b></summary>

With Studio running, use the included client and an existing local account:

```python
from getpass import getpass
from studio.sdk import Athena

client = Athena(
    "http://127.0.0.1:8010",
    email=input("Email: "),
    password=getpass(),
)
run = client.create("List actions", flow="notes", provider="Local",
                    source="TODO: Prepare slides")
print(run["plan"])
client.close()
```

The example creates a pending plan; it does not approve or execute it. See the [complete SDK example](docs/STUDIO.md#python-sdk) to approve a specific plan, wait for execution and download the result.

</details>

## Contributing

Athena welcomes reproducible bug reports, tool ideas, documentation improvements and code contributions.

- Consult the [roadmap](docs/STORIES.md) before proposing a major feature.
- [Open an issue](https://github.com/Srujan-Sannakki/Athena/issues) for bugs and suggestions.
- Read the [contributing guide](CONTRIBUTING.md) before opening a pull request.
- Report vulnerabilities privately using the [security policy](SECURITY.md). Do not include secrets or personal workspace data in issues or pull requests.

---

<p align="center">
  <a href="docs/README.md"><b>Documentation</b></a> ·
  <a href="docs/STORIES.md"><b>Roadmap &amp; known gaps</b></a> ·
  <a href="CHANGELOG.md"><b>Changelog</b></a> ·
  <a href="SECURITY.md"><b>Security</b></a> ·
  <a href="CONTRIBUTING.md"><b>Contribute</b></a>
</p>

## License

Athena is released under the [MIT License](LICENSE).
