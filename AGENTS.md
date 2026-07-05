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

- **`requirements.txt` is incomplete**: it is missing `scipy`, `numpy-financial`, `mortgage`, `riskfolio-lib`, `cashflower`, and `chromadb` which are needed at runtime. The update script installs from both `requirements.txt` and `pyproject.toml` to cover all deps.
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
- **Commit messages:** Prefer Conventional Commits-style subject (`type(scope): imperative summary`), one blank line, then body as **`-` bullet lines** (same shape as `7e1b059` — multi-line, readable prose, not a single wrapped paragraph). Supply text for the user to paste; **do not** run `git commit` unless they explicitly ask.
- **Linear release attribution:** For work tied to Linear/GitHub-synced issues, ensure a Linear issue reference such as `VES-123` appears in a stable, release-scannable location: branch name, PR title/body, and especially the squash/merge commit title. Regular commit subjects can stay Conventional Commits-style, but when supplying final commit/PR text for release-tracked work, include the relevant `VES-xxx` reference so Linear continuous releases can attach the issue automatically.
- **Git staging:** When they ask to commit only “this round” of work, `git add` just those paths; they may use `git reset --soft` to the parent commit and recommit with the supplied message.
- When they push back on “quick fix” framing, they usually want a **traced hypothesis**: which layer owns the bug (UI → SSE client → API → LangGraph node → persistence), what was observed at each step, and a fix that survives the next scenario — not a single hotfix in isolation.
- For fundraising or positioning copy, treat their draft as the source of truth for **voice, ICP, and stakes**. Revise in place; avoid swapping in generic VC-template structure unless they ask for a format change.
- In UI/layout work, avoid drive-by spacing or Tailwind class changes the user did not ask for (for example removing `pb-6` on the shell main column). DevTools “Changes” can refer to a nested element; confirm which node they mean before editing.
- They sometimes sequence multi-track work explicitly (for example deferring citation polish while verification is in flight); follow the ordering they state and avoid landing UI that assumes a pipeline stage that is intentionally later.
- **Reading before guessing:** When uncertain about a library, internal API, or implementation pattern, user insists on reading the actual source files first (`readfile` / `Read` tool). Do not invent patterns or guess interfaces — find and read the real implementation before designing anything that depends on it.
- **Essay / writing critique:** When asked to "审视" (review/critique) writing, deliver structural and logical critique first; do not start rewriting until the user explicitly says to proceed. Preserve the author's narrative complexity and word count — do not compress or simplify unless asked.

## Learned Workspace Facts

- **`ThinkingBlock.tsx`:** hooks must not run after conditional early returns (Rules of Hooks — wrong placement once blanked chat after send). If the “Thinking” shimmer stalls mid-sweep, inspect motion `key`, stage label churn, and CSS easing before assuming SSE or backend failure.
- **Guardian / verification "not running" or SSE stalling:** confirm the LangGraph branch emits verification events, SSE forwards the payload shape the client expects, and `useAgentAnalyzeStream` / `chatPageReducer` merge them. Backend-only changes won’t show if the stream drops the event. If SSE stalls after “verification disabled” messages, the cause is usually the **AI critic** still triggering revisions — disable `ai_critic_enabled` (not Guardian). Noisy/empty “thinking”: inspect **session/history assembly** and **stream framing** (chunk boundaries, deduping) before swapping models.
- Chat **`propose_*` and tool results:** two gates—tool permission then **ledger proposal-group approval** (`POST /agents/proposal-groups/{id}/items/{item_id}/approve` or `POST /agents/proposal-groups/{id}/approve-all`); chat text is not the second step. `resolve_tool_permission_stream` may run the handler before the Responses loop appends outputs; backend may need an inline **`ToolResultEvent`** with `proposal_group`. When rebuilding approvals, `output` is `FrozenJsonValue`—use **`thaw_json_value`**. Session rows store approvals as snapshots; prefer **read-time hydration** via `ProposalService.get_proposal_group` over PATCHing stored JSON.
- **Data model rules:** Hierarchical categories (VES-76): treat `category_id` / leaf rows as the write contract; allow duplicate leaf names under different parents but not under the same parent — use IDs/paths not flat name strings. Do not leave `debug_runtime` / `write_debug_log`, local ingest `fetch` probes, or `# region agent log` / NDJSON scrapers in `chat_service`, orchestrator loops, the frontend controller, or ledger tools after a fix lands — time-boxed investigation only.
- **Accounts overview wealth trajectory** should match the Quant page: drive **`NetWorthTrendChart`** from **`useQuantDeepscan`** / `POST /quant/deepscan` → **`metrics.monthly_snapshots`** (same `get_net_worth` + monthly cash-flow rollup as Quant). Do not rebuild net worth from the transactions list in the browser — it diverges from journal posting and reads wrong. Use shadcn **`Tabs`** (or the chart’s own range control) for period selection consistently. Keep overview copy **end-user facing** (no pipeline/deepscan implementation detail in the UI). Avoid **emerald/rose vertical accent strips** beside assets vs liabilities; semantic green/red stays for **trend indicators** only.
- **Gemini (Generative Language) tool declarations:** `Schema.enum` is string-only; **non-string enums** (e.g. integer tenors) must not be sent—use **`description` + runtime validation** (or rely on `gemini_responses` **`_sanitize_schema`**, which drops non-string `enum` values). JSON Schema **`"type": ["x", "null"]`** is not accepted; use **`"type": "x"`** with **`nullable: true`** (the sanitizer can map type arrays to that shape).
- **Proposal group `409` on PATCH / approve / reject:** not always a simple version skew. If the body includes **`proposal_group`**, merge and retry with the new **`version`**. If **`detail`** only (e.g. **not actionable** / **`failed`**) and **no** `proposal_group`, **GET** `/agents/proposal-groups/{id}` to sync UI—edits will not apply while the group is failed server-side.
- **Dual-layer LangGraph verification + delayed answer output:** `synthesis → guardian → ai_critic → {revise: synthesis | pass: finalize}`. Guardian is the deterministic pre-check (flags only); the **AI critic** is an LLM (`grok-4-1-fast-reasoning`, fixed to xAI even when synthesis runs on Gemini) that audits every standalone number in the draft against `collected_facts` and can route back to synthesis with `critic_feedback` (capped by `ai_critic_max_revisions`, default 1). **Synthesis no longer streams `AnswerDeltaEvent`** — chunks are buffered into `state.pending_answer_chunks`, and `_finalize_node` bursts them in order immediately before `RunCompletedEvent`. Reasoning/tool/verification events still stream live so the user keeps seeing "the AI is working". Revise re-entry forces `tool_choice="none"` so the rewrite cannot re-run tools. Any critic LLM failure degrades to flagged-pass — the answer always ships. Toggle: `settings.ai_critic_enabled` / `AI_CRITIC_ENABLED`. Spec: [`docs/superpowers/specs/2026-04-19-ai-critic-verification-node-design.md`](docs/superpowers/specs/2026-04-19-ai-critic-verification-node-design.md).
- **Runtime skills (Claude Code–style):** discovery list + blocking rules live in `build_unified_system_prompt(..., skill_runtime_section=...)`. The model loads full `SKILL.md` via the native **`Skill`** tool (`vestry/orchestrator/tools.py`). Per-actor toggles use `GET/PUT /agents/skills/preferences` (RAG table `rag_user_skill_preferences`); **`PUT` returns 503** when `MemoryService` is unavailable. Chat and tool-permission resume set `skill_invocation_scope` in `chat_service` so the handler can load prefs. Legacy `Orchestrator` also injects the skill catalog (default prefs). Regenerate OpenAPI / Orval when schema paths change.
- **Skill companion files (base-directory pattern):** `SKILL.md` is the entry point and hard-constraint index only; detail is split into same-directory companion docs (`workflow.md`, `output-contract.md`, `validation-checklist.md`, `evidence.md`). The `Skill` tool prepends `Base directory for this skill: <skill_dir>` to `protocol_markdown` — matching Claude Code's disk-skill behaviour — so the model reads companions on demand rather than having them auto-inlined. Do **not** auto-concatenate companion files into the system prompt. Tests assert `skill_root` is present in the tool result and companion files are **not** in `protocol_markdown`.
- **Travel advisor module:** `vestry/agents/travel/` (`calcs.py`, `tools.py`, `facts.py`) + 4 orchestrator tools (`travel_destination_cost_search`, `travel_budget_builder`, `travel_scenario_compare`, `travel_recovery_plan`) registered in `create_tool_registry`. The `travel-budget` skill requires mandatory destination-cost web research whenever a trip is planned and must output: verdict, scorecard, tested budget scenarios, destination evidence, financial impact, recovery plan, and action plan. Tests: `tests/test_travel_advisor_calcs.py`, `tests/test_travel_advisor_tools.py`.
- **AI critic default-off:** `ai_critic_enabled` in `Settings` / `AI_CRITIC_ENABLED` env var defaults to **`False`** as of Apr 25 2026. Guardian deterministic fact verification (`VerificationNodeService`) stays enabled by default — only the AI critic revision loop was disabled. If SSE stalls after "verification disabled" messages, the cause is usually the AI critic still triggering revisions; disabling Guardian is not the fix. To re-enable the AI critic, set `AI_CRITIC_ENABLED=true` (env) or instantiate with `ai_critic_enabled=True`.
