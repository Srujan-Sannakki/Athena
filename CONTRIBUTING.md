# Contributing to Athena

Start with [architecture](docs/architecture.md) and the [story tracker](docs/STORIES.md). Pick one behavior and describe the result a user should see.

## Set up

Run from the repository root with Python 3.11+ and Bash. Node.js is needed for JavaScript syntax checks.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
bash scripts/check.sh
```

For the PostgreSQL integration test, set `ATHENA_TEST_DATABASE_URL` to a disposable test database. The test creates tables and writes runs. Without it the PostgreSQL test skips. The check script uses a temporary Studio database.

## Before opening a pull request

- Add a regression test that demonstrates the behavior. For interface changes, try a narrow screen and keyboard navigation.
- Keep approval checks on the server. Check workspace isolation when adding a new read or write route.
- Use synthetic data. Follow the [security policy](SECURITY.md) if the change concerns private data.
- Document changes to commands, settings or output labels. Update the [story tracker](docs/STORIES.md) when coverage changes.
- Include the commands you ran and any skipped checks. A local model stub does not establish live provider compatibility.
