# AGENTS.md

## Cursor Cloud specific instructions

### Services overview

| Service | How to start | Port | Notes |
|---------|-------------|------|-------|
| PostgreSQL 16 (Ledger DB) | `docker compose up -d ledger_db` | 5434 | Must be healthy before backend starts |
| FastAPI backend | `source venv/bin/activate && uvicorn vestry.presentation.app:app --reload --host 0.0.0.0 --port 8000` | 8000 | Requires venv activated and DB running |
| Vite frontend | `cd frontend && npx vite --host 0.0.0.0 --port 5173` | 5173 | Or `npm run dev` |
| Jaeger (tracing) | Optional — `docker compose up -d jaeger` | 16686 | Backend degrades gracefully without it |

### Startup sequence

1. Ensure Docker daemon is running (`sudo dockerd &>/tmp/dockerd.log &` if needed)
2. `docker compose up -d ledger_db` — wait for healthy
3. `source venv/bin/activate && alembic upgrade head` — apply any pending migrations
4. Start backend: `source venv/bin/activate && uvicorn vestry.presentation.app:app --reload --host 0.0.0.0 --port 8000 &`
5. Start frontend: `cd frontend && npx vite --host 0.0.0.0 --port 5173 &`

### Auth

All API endpoints require an `Authorization: Bearer <token>` header. In dev mode (no `VESTRY_API_TOKEN` env var), any token value works — e.g. `Bearer dev-token`.

### Python environment (`venv`)

- Local backend/tooling uses a **stdlib `venv` at the repo root** (`venv/`), not Poetry, Conda, or an implicit `.venv` unless the team documents a switch.
- **Always** `source venv/bin/activate` before `uvicorn`, `alembic`, `pytest`, `just test`, `ruff`, or `pip install …` in a fresh shell. If imports or entrypoints fail with “module not found,” the first check is whether the active interpreter is `venv/bin/python`.
- Cloud agents and docs should keep examples consistent with that path (`source venv/bin/activate && …`).

### Gotchas

- **Dependencies:** `pyproject.toml` is the dependency source; desktop uses `desktop/requirements-runtime.lock`. Memory V2 has no Chroma, Voyage embedding or pgvector dependency. There is no root `requirements.txt`.
- **Pre-existing test failures**: 3 test files fail to collect (`test_factories.py`, `test_pipeline_resilience.py`, `test_router.py`) due to missing `ExecutionPlan` import. 16 other tests fail from pre-existing assertion/attribute mismatches. 372 tests pass.
- **Frontend install vs. build are separate issues**: Cloud agents should preinstall frontend deps with `cd frontend && npm ci --legacy-peer-deps` (the repo now wires this through `.cursor/environment.json`). That makes local `biome`, `tsc`, and `vite` binaries available, but `cd frontend && npm run build` still fails because of a large pre-existing TypeScript error backlog in legacy/stale frontend surfaces and generated API typings. Vite dev server and targeted Vitest runs still work.
- **Docker in Cloud VM**: Requires `fuse-overlayfs` storage driver and `iptables-legacy`. Docker socket may need `chmod 666 /var/run/docker.sock` after daemon start.
- **Frontend landing page**: The root route `/` shows a landing page with "Request Access". Navigate to `/chat` to reach the main app.
- **OpenTelemetry noise**: Without Jaeger running, tests and backend emit OTLP connection-refused warnings to stderr. This is harmless.

### Commands reference

See `CLAUDE.md` for the full command reference. Key commands:
- Lint: `just check` (ruff) / `cd frontend && npm run lint` (biome)
- Test: `just test` (pytest)
- Format: `just fmt`

## Learned User Preferences

- In chat and UI work, the user often asks for replies in Chinese (中文).
- When debugging, the user prefers checking evidence and official provider documentation over guessing.
- **Git-native planning.** [ROADMAP.md](ROADMAP.md) owns priorities, milestones and acceptance criteria. Use the relevant section for planning and handoff. Keep routine fixes and their regressions with the code. Change the roadmap only when scope, priority or acceptance changes. Development, commits and releases require no external task service, ticket ID, estimate or status sync.
- **Slice commits.** Follow [Git handoff](.agents/skills/vestry-workflow/release-handoff.md). Split by independently reviewable behavior, keeping contract, implementation and tests together. Inspect the working tree against HEAD and preserve unrelated staged, unstaged and untracked work. Supply paste-ready messages unless the user explicitly requests commits. Use an imperative Conventional Commit subject, one blank line and readable `-` bullet paragraphs. Push, PR, merge and release each need the corresponding request.
- **Release provenance.** Trace each release from reviewed Git SHA, `VERSION` and the [product changelog](frontend/src/pages/ChangelogPage/data.ts) through the Actions run and immutable source tag to the verified public assets and updater feed. Follow the [release runbook](desktop/RELEASE_RUNBOOK.md).
- When they push back on “quick fix” framing, they usually want a **traced hypothesis**: which layer owns the bug (UI → WebSocket projector → API → `SessionActor` / `TurnCoordinator` / `VestryLoop` → persistence), what was observed at each step, and a fix that survives the next scenario — not a single hotfix in isolation.
- For fundraising or positioning copy, treat their draft as the source of truth for **voice, ICP, and stakes**. Revise in place; avoid swapping in generic VC-template structure unless they ask for a format change.
- In UI/layout work, avoid drive-by spacing or Tailwind class changes the user did not ask for (for example removing `pb-6` on the shell main column). DevTools “Changes” can refer to a nested element; confirm which node they mean before editing.
- They sometimes sequence multi-track work explicitly (for example deferring citation polish while verification is in flight); follow the ordering they state and avoid landing UI that assumes a pipeline stage that is intentionally later.
- **Reading before guessing:** When uncertain about a library, internal API, or implementation pattern, user insists on reading the actual source files first (`readfile` / `Read` tool). Do not invent patterns or guess interfaces — find and read the real implementation before designing anything that depends on it.
- **Essay / writing critique:** When asked to "审视" (review/critique) writing, deliver structural and logical critique first; do not start rewriting until the user explicitly says to proceed. Preserve the author's narrative complexity and word count — do not compress or simplify unless asked.

## Learned Workspace Facts

- **`ThinkingBlock.tsx`:** hooks must not run after conditional early returns (Rules of Hooks — wrong placement once blanked chat after send). If the “Thinking” shimmer stalls mid-sweep, inspect motion `key`, stage label churn, and CSS easing before assuming WebSocket or backend failure.
- **Guardian / verification "not running" or streaming stalls:** confirm `AnswerVerifier` emits `VerificationEvent` through the run-owned `RunEventEmitter`, then verify `SessionActor` persistence/fan-out, WebSocket projection, and `useAgentAnalyzeStream` / `chatPageReducer` merging. Backend-only changes won’t show if a transport drops the event. Noisy/empty “thinking”: inspect **active-chain context assembly** and **stream framing** (chunk boundaries, deduping) before swapping models.
- Chat **`propose_*` and tool results:** two gates—tool permission then **ledger proposal-group approval** (`POST /agents/proposal-groups/{id}/items/{item_id}/approve` or `POST /agents/proposal-groups/{id}/approve-all`); chat text is not the second step. `TurnCoordinator.resolve_tool_permission_stream` may run the handler before `ModelToolLoop` appends outputs; backend may need an inline **`ToolResultEvent`** with `proposal_group`. When rebuilding approvals, `output` is `FrozenJsonValue`—use **`thaw_json_value`**. Session rows store approvals as snapshots; prefer **read-time hydration** via `ProposalService.get_proposal_group` over PATCHing stored JSON.
- **Data model rules:** Hierarchical categories: treat `category_id` / leaf rows as the write contract; allow duplicate leaf names under different parents but not under the same parent — use IDs/paths not flat name strings. Do not leave `debug_runtime` / `write_debug_log`, local ingest `fetch` probes, or `# region agent log` / NDJSON scrapers in `turn_coordinator`, Vestry Loop modules, the frontend controller, or ledger tools after a fix lands — time-boxed investigation only.
- **Accounts overview wealth trajectory** should match the Overview page: drive **the period chart** from **`useOverviewPeriod`** / `GET /financial/overview-period`. Do not rebuild net worth from the transactions list in the browser — it diverges from journal posting and reads wrong. Use shadcn **`Tabs`** (or the chart’s own range control) for period selection consistently. Keep overview copy **end-user facing** (no pipeline/financial report implementation detail in the UI). Avoid **emerald/rose vertical accent strips** beside assets vs liabilities; semantic green/red stays for **trend indicators** only.
- **Gemini (Generative Language) tool declarations:** `Schema.enum` is string-only; **non-string enums** (e.g. integer tenors) must not be sent—use **`description` + runtime validation** (or rely on `gemini_responses` **`_sanitize_schema`**, which drops non-string `enum` values). JSON Schema **`"type": ["x", "null"]`** is not accepted; use **`"type": "x"`** with **`nullable: true`** (the sanitizer can map type arrays to that shape).
- **Proposal group `409` on PATCH / approve / reject:** not always a simple version skew. If the body includes **`proposal_group`**, merge and retry with the new **`version`**. If **`detail`** only (e.g. **not actionable** / **`failed`**) and **no** `proposal_group`, **GET** `/agents/proposal-groups/{id}` to sync UI—edits will not apply while the group is failed server-side.
- **Vestry Loop verification + answer publication:** `VestryLoop → AgentTurnExecutor / ModelToolLoop → AnswerVerifier → finalize`. The model loop may emit transient answer previews, but `AnswerVerifier` deterministically compiles and validates the typed attribution graph before `VestryLoop` publishes one canonical `AnswerDocumentEvent` and terminal event. Integrity failures fail closed; claim-local authoring defects become explicit verification flags. The asynchronous semantic evaluator is shadow-only and never rewrites or delays the live answer.
- **Runtime skills (Claude Code–style):** discovery list + blocking rules live in `build_unified_system_prompt(..., skill_runtime_section=...)`. The model loads full `SKILL.md` via the native **`Skill`** tool registered in `vestry/orchestrator/tools/registry.py`. Per-actor toggles use `GET/PUT /agents/skills/preferences`, backed by the ordinary `rag_user_skill_preferences` table in `RuntimeStore`, independently of Memory V2. `TurnContextSnapshot` installs `skill_invocation_scope` for normal turns and permission resumes so the handler can load actor preferences. Regenerate OpenAPI / Orval when schema paths change.
- **Skill companion files (base-directory pattern):** `SKILL.md` is the entry point and hard-constraint index only; detail is split into same-directory companion docs (`workflow.md`, `output-contract.md`, `validation-checklist.md`, `evidence.md`). The `Skill` tool prepends `Base directory for this skill: <skill_dir>` to `protocol_markdown` — matching Claude Code's disk-skill behaviour — so the model reads companions on demand rather than having them auto-inlined. Do **not** auto-concatenate companion files into the system prompt. Tests assert `skill_root` is present in the tool result and companion files are **not** in `protocol_markdown`.
- **General analysis runtime:** `vestry/analysis_runtime/` owns the analysis workspace and sandboxed processes; `vestry/orchestrator/tools/analysis_workspace.py` exposes `analysis_exec` and `analysis_write`. Travel and ad hoc financial calculations use this general runtime plus ledger/web evidence. The former Quant Eval Formula and four travel calculator tools are retired; do not restore those special-purpose execution paths. Tests: `tests/analysis_runtime/`, `tests/orchestrator/test_analysis_workspace_tools.py`, and `tests/test_tools_registry_golden.py`.
- **Verification is on the live path; semantic evaluation is not:** `AnswerVerifier` always performs deterministic attribution validation before final publication. `ShadowEvaluationRunner` may asynchronously measure semantic support after completion; its failures are logged/degraded and cannot keep the user’s run active or trigger a second model/tool pass.
