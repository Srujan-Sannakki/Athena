# Contributing to Athena

Start with [architecture](docs/architecture.md) and the [story tracker](docs/STORIES.md). Pick one behavior and describe the result a user should see.

## Set up

Run from the repository root with Python 3.11+ and Bash. Node.js is needed for JavaScript syntax checks.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
ATHENA_TEST_DATABASE_URL="postgresql://localhost/athena_test" bash scripts/check.sh
```

Full checks require a dedicated disposable PostgreSQL database with pgvector and schema creation privileges. Integration tests create isolated temporary schemas and remove them afterward. For database-independent checks only, run `bash scripts/check.sh --unit-only`; the full check command fails if the test database is unavailable.

## Local release check (macOS)

If PostgreSQL 17 and its matching pgvector extension are installed, run:

```bash
bash scripts/qa-local.sh
# Add real chat and embedding acceptance against local Ollama:
bash scripts/qa-local.sh --live
```

This creates an independent PostgreSQL cluster in a private temporary directory,
runs the integration suite and real deterministic CSV/meeting-note acceptance
through Studio HTTP endpoints and the worker, then stops and removes only that
temporary cluster. It does not use the Studio database, alter SQLite migration
backups or send real email. Reports are written to the ignored `.athena-qa/`
directory. The optional live test needs running loopback Ollama, a locally
installed `ATHENA_LOCAL_MODEL` (default llama3.2), and `ATHENA_EMBED_MODEL`
(default nomic-embed-text); no model downloads or cloud requests are performed.
If Docker and its python:3.12-slim image are already available, the live
container tests also run. Skips and failed release checks remain visible.

## Before opening a pull request

- Add a regression test that demonstrates the behavior. For interface changes, try a narrow screen and keyboard navigation.
- Keep approval checks on the server. Check workspace isolation when adding a new read or write route.
- Use synthetic data. Follow the [security policy](SECURITY.md) if the change concerns private data.
- Document changes to commands, settings or output labels. Update the [story tracker](docs/STORIES.md) when coverage changes.
- Include the commands you ran and any skipped checks. A local model stub does not establish live provider compatibility.
