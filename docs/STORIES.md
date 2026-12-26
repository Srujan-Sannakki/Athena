# Athena user story coverage

Scope reviewed against the 20 December 2026 user stories. Implemented indicates a local code path. Partial includes runtime dependencies, missing acceptance criteria and checks still to perform. These are engineering assessments, not acceptance sign-off. Start with the [Studio guide](STUDIO.md) and [Studio tests](../tests/test_studio.py). Phase 2 checks: [tests](../tests/test_phase2.py). Phase 3 checks: [tests](../tests/test_phase3.py). Phase 4 checks: [tests](../tests/test_phase4.py). Phase 5 checks: [tests](../tests/test_phase5.py). See also the [targeted regressions](../tests/test_regressions.py).

| Story | Status | Evidence or gap |
|---|---|---|
| US-1.1 Describe a goal in plain language | Implemented | Goal input and bounded CSV/TXT/MD/PDF/XLSX/DOCX extraction, up to 8 MiB input and 5 MiB text; PDF OCR unavailable |
| US-1.2 Get asked when something is unclear | Partial | Durable multi-turn planning clarification, resumable questions and cumulative reservations. Live provider coverage pending |
| US-1.3 Know early what Athena can’t do | Partial | Typed catalog validation, explicit unsupported response and bounded correction. LLM unsupported intent detection remains imperfect |
| US-2.1 Get a proposed team for my goal | Partial | Default goal-driven model planner generates arbitrary validated dependency graphs from the registered catalog. Live model planning untested |
| US-2.2 See the plan as a dependency graph | Implemented | Graph and typed backward-only dependencies |
| US-2.3 Know the cost and data exposure up front | Partial | Data categories and reservations shown; cloud cost is unknown until a positive reservation or explicit free-tier confirmation. Estimates are not provider bills |
| US-3.1 Edit before running | Implemented | Manual task edits, connections and ordering |
| US-3.2 Approve exactly what I saw | Implemented | Version-locked approval and immutable approved plan |
| US-3.3 Pause, resume, cancel | Implemented | Pause, resume, cancel and late-result fencing; active-time limit excludes paused time |
| US-3.4 Approve sensitive actions | Partial | Review queue and version-specific consent per external task. Outbound mutations unavailable |
| US-4.1 Parallel work | Implemented | Parallel worker claims gated by prior completion |
| US-4.2 Agents hand off work to each other | Implemented | Typed outputs scoped to explicit inputs; integration tasks and handoff events |
| US-4.3 Agents ask for help or flag problems | Partial | Agent clarification protocol blocks execution and permits a human-guided recovery proposal. Live provider coverage pending |
| US-5.1 Agents do real work with tools | Partial | Files, APIs and web tools. Optional Docker sandbox for generated Python; model test reports are not independent verification. No outbound write actions |
| US-5.2 Least-privilege permissions | Partial | Tool allowlist, task-scoped data, opt-in container sandbox without network or host files |
| US-5.3 Connect my own tools | Partial | Opt-in typed GET and operator-confirmed read-only POST adapters; MCP JSON/SSE reply parsing and discovery tested with fixtures. Live interoperability pending |
| US-6.1 Every output is checked | Partial | Decimal checks accept Indian and Western thousands separators and rupee amounts; ambiguous values are rejected. Exact quotations and day–month deadlines; inferred actions require review. Open-ended outputs stay drafts |
| US-6.2 One correction, then a human | Partial | Bounded planner correction, blocked-run AI recovery, checkpoint reuse and new approval. No autonomous rewrite of approved steps |
| US-6.3 Never fake a pass | Implemented | Separate verified totals, drafts, source excerpts and untested labels |
| US-7.1 Watch the team work | Partial | Live graph and event feed. Limited agent messages |
| US-7.2 Inspect any task | Implemented | Task detail, checkpoints, inputs, failures and attempts |
| US-7.3 Logs and history | Partial | Ordered event feed. No comprehensive redaction audit |
| US-8.1 Survive crashes | Implemented | Durable checkpoints, 30-second leases renewed every 10 seconds, expired results rejected and crash recovery tested with simulated time |
| US-8.2 Retry temporary failures | Implemented | One retry for temporary failures. Permission errors stop |
| US-8.3 Reconnect without gaps | Implemented | Complete event history fetched after reconnect |
| US-9.1 Set a budget | Partial | Call, agent, active-time and fixed reservation caps; unknown cloud cost blocks dispatch. No guaranteed provider invoice cap |
| US-9.2 Track spending live | Partial | Input and output tokens, reservations and operator-priced cost for every call. Monthly limits. No invoice reconciliation |
| US-10.1 Use different models | Partial | Gemini, OpenAI, Claude and Ollama adapters. Live credentials untested |
| US-10.2 Right model for the job | Partial | Per-task selection from measured outcomes and ratings among authorized providers. Needs five recorded tasks per type |
| US-11.1 Shared project memory | Implemented | Shared notes inside a run and workspace memory across runs, shown before approval. Live embedding quality untested |
| US-11.2 Learn across runs | Partial | Opt-in retention of finished results, semantic and keyword recall, ratings suppress poor results. No automatic fact checking |
| US-12.1 Download finished work | Implemented | ZIP files with status, checks, usage and reservations |
| US-12.2 Own and delete my data | Implemented | Email account or team isolation, deletion and 30-day run expiry |
| US-12.3 Rerun with changes | Implemented | Rerun and branch controls |
| US-13.1 Build my own team (Manual mode) | Implemented | Drag or keyboard reorder and numbered dependency editor |
| US-13.2 Save and reuse templates | Implemented | Saved configurations and team templates |
| US-13.3 Let it run (Autonomous mode) | Partial | Pre-authorized local runs only. External workflows require approval |
| US-14.1 Dry run | Partial | Zero-call estimates. Workspace tool averages after three timed completions. Token ranges remain approximate |
| US-14.2 Cost-quality choices | Partial | Fast or thorough editorial review for writing and web research only |
| US-15.1 Trace every claim to its source | Partial | Source record indexes, lines and links. Editors recheck passage IDs. No claim-level coverage guarantee |
| US-15.2 Ask why | Partial | Tool purpose, dependencies and exposure. No model-authored decision journal |
| US-15.3 Confidence labels | Implemented | Confidence and checks displayed with outputs |
| US-16.1 Rerun one step | Implemented | Rerun selected task and dependent steps |
| US-16.2 Branch a run | Implemented | Branch comparison with bounded text previews |
| US-16.3 Replay | Implemented | Ordered event replay slider |
| US-17.1 Rate results | Implemented | Ratings and notes |
| US-17.2 Agent scorecards | Partial | Tool scorecards plus scores by model and task type. No template-specific attribution |
| US-17.3 Evaluation suites | Partial | Output fragment assertions and a one-task model comparison with ratings. No scored benchmark suite |
| US-18.1 Prompt-injection defence | Partial | Pattern screening, hidden text removal, output cleaning and structural limits. Residual injection risk |
| US-18.2 Sensitive-data protection | Partial | Validated card, Aadhaar, PAN, GSTIN, UPI and key masking; outbound credential refusal. No name or address detection |
| US-18.3 Policy rules | Partial | Admin rules per tool, website allow and deny lists, monthly limits. No per-recipient rules |
| US-18.4 Secrets vault and kill switch | Partial | Keychain adapter and workspace stop. In-flight third-party requests cannot be revoked |
| US-19.1 Shared workspaces | Partial | Team membership and comments. Self-hosted multi-user deployment untested |
| US-19.2 Roles | Partial | Local email registration, session expiry and team role checks. Team provisioning remains operator-managed |
| US-19.3 Hand off to a human | Partial | Assignment and comments. No automatic continuation from a human answer |
| US-20.1 Scheduled runs | Partial | Weekly or one-off snapshot schedules. No fresh data ingestion on a timer |
| US-20.2 Event triggers | Partial | Authenticated webhooks. Folder and inbox watchers absent |
| US-20.3 Notify me where I am | Partial | Workspace status notifications while Studio is open. No Slack or phone approvals |
| US-21.1 Template gallery | Partial | Starter gallery. Some domain-specific teams absent |
| US-21.2 Guided first run | Implemented | Guided sales example |
| US-21.3 Plain-language plan summary | Implemented | Plain-language plan overview |
| US-22.1 API and SDK | Partial | REST and Python client. No published package |
| US-22.2 Custom tool plugins | Partial | Read-only tool registration with one string or typed scalar arguments. No arbitrary nested input schemas |
| US-22.3 Self-hosted and offline mode | Partial | Standalone local mode and Ollama adapter. Live local model untested |
| US-22.4 Export results anywhere | Partial | Excel, CSV, Markdown, ZIP and print. No PowerPoint, Docs or Notion delivery |
| US-23.1 Keyboard and screen-reader support | Partial | Labels, focus styles and keyboard alternatives. Full accessibility audit pending |
| US-23.2 Mobile companion | Partial | Responsive login scene regression and 390 × 844 browser capture. No remote mobile deployment |
| US-23.3 Voice and multilingual input | Partial | Browser voice recognition and Unicode goals. No end-to-end translation tests |


## Product readiness

- Optional Google OAuth, explicit account linking, mailbox verification and password recovery implemented; live provider configuration and acceptance testing pending.
- Curated built-in marketplace, webhook event deduplication, and retryable email outbox implemented. Arbitrary third-party executable plugins are not installed.
- Production deployment assets and HTTP integration checks added; latest full PostgreSQL run, real-world model and public deployment acceptance remain release gates. See the [release readiness review](RELEASE_READINESS.md) for verified results and remaining risks.
