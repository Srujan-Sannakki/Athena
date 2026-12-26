# Changes

## Unreleased

- Public landing page with Athena's original owl constellation, procedural star field, cursor interaction, reduced-motion support and the existing sign-in flow.
- Release hardening: bounded request handling, production rate limits, content-safe request references, protected operational metrics, worker backoff, operator dispatch quotas, concurrent-workspace regressions and private backup/restore-rehearsal scripts. Production rollout and current full integration acceptance remain gates.

- Phase 4: independent review, bounded corrections, guarded retrieval, redaction, workspace policies and durable model usage reservations.
- Phase 5: optional Google sign-in and explicit linking, verified-email recovery, curated marketplace kits, deduplicated webhooks and durable email notifications. Added a reference HTTPS deployment and PostgreSQL integration checks.

- PostgreSQL-only runtime across Studio and legacy CSV workflows; pgvector-backed semantic search, protected SQLite backups, row-level migration audit, and PostgreSQL integration tests.

- Phase 3: opt-in workspace memory with local embeddings and pgvector, upstream agent notes, per-model outcomes and ratings, approval-gated model selection, comparison workflow, and memory-aware SDK.

- Prepared the project for public release: MIT license, privacy-preserving commit attribution, neutral documentation, and restored PostgreSQL test discovery.

- Phase 1 orchestration: dynamic default goal planning, persistent clarification and planning receipts, per-agent model selection, typed integration and handoff events, and AI-proposed recovery with compatible checkpoint reuse, cumulative reservations and fresh approval. Added regression coverage for clarification, unsupported goals, recovery and file privacy.

- Restyled Studio with a near-black plum palette, lavender gradients, violet surfaces and blue primary actions, plus a coordinated light theme.

- Introduced the Athena Command Center with live workspace run counts, search and filters, a searchable agent directory, tool performance, run details and light/dark themes. Fixed file attachment selection.

- Grouped shared planning, agent coordination, monitoring and source readers under `core/`. Python imports such as `import goals` now use `from core import goals`. The launch commands are unchanged.
- Moved the [Studio guide](docs/STUDIO.md), [user stories](docs/STORIES.md) and [original dashboard manual](docs/legacy.md) into the documentation directory.
- Added [sample walkthroughs](examples/README.md) and a common check command.

## Earlier Studio milestones

- Account access and review queue added local sign-in, previous workspace import, per-task consent and direct research sources.
- Studio redesign introduced the responsive workspace, quick starts and task inspection layout.
