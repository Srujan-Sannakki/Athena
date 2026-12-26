# How Athena Studio works

[Documentation](README.md) / Architecture

Studio runs in a single FastAPI process. Three background workers use the athena_studio schema in PostgreSQL. The original dashboard keeps separate tables in the same database. Studio uses repeatable-read snapshots and a transaction-scoped advisory lock to serialize writes across processes. Tool calls run outside the lock. PostgreSQL is the sole runtime database; the legacy CSV workflow uses another schema in the same database. pgvector runs semantic retrieval, and SQLite files are read only by the migration utility.

## Follow one run

| Step | Code | What happens |
| --- | --- | --- |
| 1. Sign in | [accounts.py](../studio/accounts.py), [access.py](../studio/access.py) | A local session or team token identifies the workspace and role. |
| 2. Preview | [studio.js](../web/studio/studio.js), [api.py](../studio/api.py) | The browser asks for a preview. AI planning is a separate request that can use a model call. |
| 3. Validate | [tools.py](../studio/tools.py) | The server checks enabled tools, input types and dependency order. |
| 4. Approve | [engine.py](../studio/engine.py) | The server checks the version and external task indexes before releasing work. |
| 5. Run | [engine.py](../studio/engine.py), [models.py](../studio/models.py) | Workers claim tasks, reserve model allowances and save results. A stale worker cannot overwrite a newer claim. |
| 6. Inspect | [api.py](../studio/api.py), [workbook.py](../studio/workbook.py) | Select **Inspect** on a task card to see its saved output. Finished runs expose a ZIP with files and checks. |

## The guided example

```mermaid
flowchart TD
    V[Validate records] --> T[Calculate grouped totals]
    V --> A[Find blank and unusual amounts]
    T --> R[Prepare report]
    A --> R
    R --> C[Recompute and compare]
```

Totals and anomaly detection can run concurrently. The report needs both results. A mismatch at verification blocks publication. To investigate, inspect the failed task and its inputs, then branch the run to make changes without overwriting the original.

## Where to change a feature

- **New integration** — Start with [extensions.py](../studio/extensions.py) and the [registration guide](STUDIO.md#team-deployment-and-extensions).
- **Research** — [core/research.py](../core/research.py) ranks passages, [core/web_sources.py](../core/web_sources.py) reads public pages, and [core/prices.py](../core/prices.py) handles historical closes.
- **Interface** — [web/studio/](../web/studio/) contains the objective form, editor, review queue and login screens. The parent [web/](../web/) holds the older dashboard.
- **Launchers** — [start-studio.sh](../start-studio.sh) starts the standalone app. [start-mac.sh](../start-mac.sh) starts the older service. [athena.py](../athena.py), [runs.py](../runs.py) and [web_app.py](../web_app.py) preserve the command-line and original browser entry points.

## Limits

The queue is designed for a single machine. Lease recovery can repeat an external call. Reservation caps track configured estimates. Source checks validate passage references and cannot establish that every interpretation is correct. See [story coverage](STORIES.md) for open work.
