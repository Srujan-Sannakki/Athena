<p align="center">
  <img src="docs/assets/readme/hero.svg" width="100%" alt="Athena Studio — One idea. A whole team to finish it. Plan the work, approve the team and review the evidence.">
</p>

<p align="center">
  <strong>Goal-driven AI orchestration with human approval, durable execution and reviewable evidence.</strong>
</p>

<p align="center">
  <a href="LICENSE">MIT license</a> ·
  Python 3.11+ ·
  <a href="docs/STUDIO.md#postgresql-storage">PostgreSQL + pgvector</a> ·
  <a href="docs/RELEASE_READINESS.md">Active development</a> ·
  <a href="https://github.com/Srujan-Sannakki/Athena/actions/workflows/checks.yml">CI results</a>
</p>

<p align="center">
  <a href="#run-your-first-task"><img src="docs/assets/readme/quick-start.svg" width="48%" alt="Start Athena — install and run your first objective"></a>
  <a href="#interactive-walkthrough"><img src="docs/assets/readme/walkthrough.svg" width="48%" alt="See a run — explore a verified CSV example"></a>
  <a href="#connect-coding-tools"><img src="docs/assets/readme/integrations.svg" width="48%" alt="Connect your tools — Claude Code, Codex and MCP"></a>
  <a href="#documentation-and-support"><img src="docs/assets/readme/docs.svg" width="48%" alt="Developer resources — SDK, architecture and deployment"></a>
</p>

<p align="center">
  <a href="#command-center">Studio</a> ·
  <a href="#choose-a-starting-point">Use cases</a> ·
  <a href="#how-a-run-works">Architecture</a> ·
  <a href="#capabilities">Capabilities</a> ·
  <a href="#connect-coding-tools">Integrations</a> ·
  <a href="#documentation-and-support">Support</a>
</p>

---

## Meet Athena

Athena coordinates agents and registered tools around an objective. Describe the outcome, inspect a proposed team, and authorize the work. Every approved run retains its plan, progress, tool-specific checks and deliverables.

<p align="center">
  <img src="docs/assets/readme/command-center.svg" width="100%" alt="Illustration of Athena Studio: command center with run metrics, recent activity, approval queue and navigation. Sample data.">
</p>

| **Plan what matters** | **Control what runs** | **Review the evidence** |
| --- | --- | --- |
| Goal-driven planning, clarification and typed task dependencies. | Inspect provider routes, permissions and budgets before approval. | Follow tasks, checkpoints, sources, checks and downloadable results. |

> **Project status:** active development. Athena is designed for local use with production deployment configuration available. The [release-readiness report](docs/RELEASE_READINESS.md) documents validation and remaining launch gates. A passing check does not mean every AI-generated result is correct.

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

Studio supports email-and-password accounts and optional Google sign-in. When SMTP is configured, new local accounts must verify their email with a six-digit code; password recovery uses an emailed link. Google OAuth and SMTP require operator configuration. Team mode is separate from personal accounts.

- [Account registration, recovery and Google sign-in](docs/STUDIO.md#optional-google-sign-in-and-verified-email)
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
available in the header. Athena Support offers searchable self-service help and documentation links from the workspace and public welcome screen.

[Studio guide →](docs/STUDIO.md#command-center)

## Interactive walkthrough

**Follow a supported workflow right here in the README.** Expand each stage to inspect the sample inputs, the team, the expected outputs and the verification checks. To execute it yourself, use the guided example in Studio.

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

<p align="center">
  <img src="docs/assets/readme/workflow.svg" width="100%" alt="Objective, plan, human approval, execute, review; PostgreSQL and pgvector persist the records.">
</p>

The orchestrator proposes work. The execution engine enforces the approved plan, permissions, dependencies and budget reservations.

<details>
<summary><b>Explore the full execution graph</b></summary>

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

The model cannot grant itself new tools or permissions.

</details>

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

## Workspace memory

<p align="center">
  <img src="docs/assets/readme/memory.svg" width="100%" alt="Workspace notes and preferences can be saved, semantically retrieved with pgvector and used as planning context when permitted.">
</p>

Save preferences and relevant notes in a workspace. When configured and permitted, semantic memory retrieval can provide related context for future objectives. Memory does not approve work, prove correctness or guarantee improvement.

[Memory guide](docs/STUDIO.md#workspace-memory) · [Model performance and selection](docs/STUDIO.md#model-performance-and-selection)

## Connect coding tools

<p align="center">
  <img src="docs/assets/readme/clients.svg" width="100%" alt="Claude Code, Codex and the Python SDK connect to Athena through scoped keys or its local API.">
</p>

Coding clients can propose objectives and retrieve permitted results using scoped, revocable connection keys. Plans still need human approval in Studio. Direct model reviews, when enabled, use separate permissions and consume the configured provider budget.

1. Open **Integrations** in Studio as a workspace administrator.
2. Create a separate connection key for the client and select only the necessary permissions.
3. Run the setup helper from the Athena repository.

<details>
<summary><b>Claude Code</b></summary>

```bash
bash scripts/connect.sh claude
python3 integrations/athena/server.py check claude
```

Start a new Claude Code session and use `/athena:plan` to submit an objective. Approve it in Athena before execution.

</details>

<details>
<summary><b>Codex and other MCP clients</b></summary>

```bash
bash scripts/connect.sh codex
python3 integrations/athena/server.py check codex
```

For a generic stdio client, use the connector's setup instructions and configure the local MCP server. Never paste the connection key into prompts or commit it to source control.

</details>

[Complete MCP connection guide](docs/STUDIO.md#connect-coding-tools-mcp) · [Python SDK](docs/STUDIO.md#python-sdk) · [Connection source](integrations/athena/)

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

- Email accounts, optional Google OAuth, configured email verification and recovery, and workspace isolation.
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

The [release-readiness report](docs/RELEASE_READINESS.md) records hosted extended QA and remaining validation. The live CI badge above reports the latest branch checks. Controlled model responses in tests do not guarantee live-provider availability or output quality.

With Python and Node.js installed, from the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
bash scripts/check.sh
```

Full checks require a disposable PostgreSQL database with pgvector configured through `ATHENA_TEST_DATABASE_URL`. Hosted CI provisions a test database. For explicitly limited local checks, run `bash scripts/check.sh --unit-only`; database integration tests are then skipped.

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

## Documentation and support

| Resource | Where to start |
| --- | --- |
| **User guide** | [Studio documentation](docs/STUDIO.md) — accounts, objectives, memory, providers and tools. |
| **Quick start** | [Guided examples](examples/README.md) — try a local run without an AI API key. |
| **Developer guide** | [Architecture](docs/architecture.md) · [Python SDK](docs/STUDIO.md#python-sdk) · [MCP](docs/STUDIO.md#connect-coding-tools-mcp) |
| **Deployment** | [Production deployment](docs/DEPLOYMENT.md) · [Isolated runner](docs/RUNNER.md) |
| **Release status** | [Readiness and remaining gates](docs/RELEASE_READINESS.md) · [User stories](docs/STORIES.md) |
| **Security** | [Security policy](SECURITY.md) · [System audit](docs/SECURITY_AUDIT.md) |
| **Issues & ideas** | [GitHub Issues](https://github.com/Srujan-Sannakki/Athena/issues) |
| **Support** | Open Athena Studio and select **Support** for searchable help. |

Report reproducible problems with synthetic input, the affected commit and the error. Report security concerns privately using the security policy, never in a public issue.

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
