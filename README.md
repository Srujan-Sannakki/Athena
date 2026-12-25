<p align="center">
  <img src="docs/assets/athena.svg" width="100%" alt="Athena — Plan the work. Approve the plan. Check the result.">
</p>

<p align="center">
  <strong>A local workspace for planning, running and checking multi-agent tasks.</strong>
</p>
<p align="center">
  <a href="#run-your-first-task">Quick start</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="examples/README.md">Examples</a> ·
  <a href="docs/architecture.md">Architecture</a> ·
  <a href="docs/STUDIO.md#python-sdk">Python SDK</a> ·
  <a href="docs/STORIES.md">Roadmap</a>
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-315ce4">
  <img alt="API FastAPI" src="https://img.shields.io/badge/API-FastAPI-087f78">
  <img alt="Studio PostgreSQL" src="https://img.shields.io/badge/Studio-PostgreSQL-19376a">
  <img alt="Status in development" src="https://img.shields.io/badge/status-in%20development-7355c7">
</p>

Give Athena an objective, inspect the proposed team, then approve the work. Each task records its inputs, attempts and checks. You can pause a run, inspect a failed step or branch from a saved result.

## Run your first task

Use Python 3.11 or newer and Bash. On macOS the launcher uses Homebrew PostgreSQL 17. For other hosts configure `ATHENA_DATABASE_URL` or add `--sqlite`. Read the [migration guide](docs/STUDIO.md#postgresql-storage) before upgrading. The first launch installs dependencies into a local virtual environment. The sample runs without an AI key.

```bash
git clone https://github.com/Srujan-Sannakki/Athena.git
cd Athena
bash start-studio.sh --offline
```

1. Open [Athena Studio](http://127.0.0.1:8010/) and create a local account.
2. Select **Try a guided example** → **Preview plan**. Review how the analyst and anomaly checker use the same rows.
3. Select **Create run** → **Approve version 1**. Open **Deliverables** when all five tasks finish.

**Check the result.** The sample has four orders. West has two amounts, 10 and 7. East has 5 and one missing amount. Open `totals.csv` to confirm **West 17.00** and **East 5.00**. The fourth record should appear as excluded in `records.csv`.

[Try your own CSV](examples/README.md#orders-by-city) · [Inspect a checkpoint](docs/architecture.md#follow-one-run) · [Review data exposure](docs/STUDIO.md#limits-and-privacy)

## Choose a starting point

| Goal | What Athena does | What to check |
| --- | --- | --- |
| Summarize a CSV | Groups amounts and recomputes totals independently | Units, excluded rows and flagged values |
| Extract meeting actions | Finds marked tasks and matches each to a source line | Inferred owners and dates |
| Research a question | Collects public sources and can draft a cited answer | Whether each passage supports its claim |
| Write Python and tests | Generates a module and tests, then parses their syntax | Run tests separately in an isolated environment |
| Build a custom team | Connects tool outputs to compatible inputs | Dependencies, data sharing and call limits |

### Other launch options

Stop the running server with Ctrl+C before switching modes.

| Command | Use it for |
| --- | --- |
| `bash start-studio.sh` | Studio with network tools and configured model providers |
| `bash start-studio.sh --gemini` | Studio with an interactive Gemini key prompt |
| `bash start-mac.sh` | [Original FastAPI dashboard with PostgreSQL](docs/legacy.md) on port 8000 |

Keep Studio on a trusted local machine. The email address identifies a local account. Studio does not verify mailbox ownership. [Read the access guide](docs/STUDIO.md#account-and-access) before using shared provider keys.

## How a run works

```mermaid
flowchart TD
    A[Objective] --> B[Preview team and permissions]
    B --> C{Approve this version?}
    C -->|Revise| B
    C -->|Approve| D[Workers run eligible tasks]
    D --> E{Checks complete?}
    E -->|Blocked| F[Inspect and branch]
    F --> B
    E -->|Passed| G[Download files and check records]
```

The review queue groups pending, blocked and paused runs. External steps require explicit consent. A completed run can contain a draft, a verified calculation or untested code. Check each file’s label before using it.

## Explore the repository

| Path | Contents |
| --- | --- |
| [studio/](studio/) | Accounts, FastAPI routes, queue, tools, model adapters and SDK |
| [core/](core/) | Planning, orchestration, monitoring and research modules |
| [web/studio/](web/studio/) | Studio interface and artwork |
| [examples/](examples/) | Small inputs with expected outcomes |
| [docs/](docs/README.md) | Setup, architecture, integration guides and story status |
| [scripts/](scripts/) · [tests/](tests/) | Project checks and regression tests |

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changes](CHANGELOG.md) · [Known gaps](docs/STORIES.md)
