# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Vestry** is an AI-powered personal finance intelligence system. Its core premise is a **Dual-Core Architecture** that separates deterministic financial calculations (PostgreSQL ledger) from probabilistic LLM reasoning (multi-agent pipeline) to prevent AI hallucinations on numbers.

## Commands

### Backend
```bash
just dev              # FastAPI dev server on port 8000 (hot reload)
just cli              # TypeScript Ink CLI (/book, /query commands)
just cli-build        # Build CLI bundle (packages/cli/dist/vestry.js)
just cli-link         # Link CLI globally for local usage
just test             # Run all pytest tests
just test tests/path/test_file.py::test_name  # Single test
just coverage         # Test coverage report
just fmt              # Format + auto-fix with ruff
just check            # Lint check only (no writes)
just clean            # Remove __pycache__, .pytest_cache, .ruff_cache
```

### Frontend
```bash
cd frontend && npm run dev       # Vite dev server on port 5173
cd frontend && npm run build     # Production build
cd frontend && npm run lint      # Biome linter
cd frontend && npm run codegen   # Regenerate TS types from running backend
just codegen-offline             # Export OpenAPI schema + generate types (no server needed)
```

### Full Stack
```bash
just start            # Start all services (./start.sh all)
just restart          # Kill existing + fresh start
just stop             # Stop all dev services
```

### Docker & Database
```bash
just docker-up        # Build + start all Docker services
just docker-rebuild   # Clean rebuild (no cache)
just docker-logs      # Stream all service logs
just docker-logs-brain   # FastAPI logs only
just db-cli           # Connect to PostgreSQL console
just db-reset         # WARNING: destroys all data
```

### Database Migrations
```bash
alembic upgrade head  # Apply all pending migrations
```

## Architecture

### Dual-Core Design
- **Core A (Deterministic)**: PostgreSQL 16 ledger at port 5434. All financial numbers live here. Double-entry bookkeeping via SQLAlchemy async + Alembic migrations in `alembic/`.
- **Core B (Probabilistic)**: LangGraph-orchestrated multi-agent pipeline that reasons *about* ledger data but never invents numbers.

### Backend Layers (Clean Architecture)

```
vestry/
├── domain/          # Entities + interfaces (no external deps)
├── application/     # Business logic, pipeline orchestration
├── infrastructure/  # LLM clients, RAG, market data, DB adapters
├── ledger/          # PostgreSQL subsystem (models, repositories, db.py)
├── agents/          # 4-agent family: Scout, Quant, Guardian, Strategist
├── orchestrator/    # LangGraph routing + agent DAG
├── presentation/    # FastAPI app, routers, Pydantic schemas
├── prompts/         # Agent system prompts (runtime vs. registry split)
└── config.py        # Pydantic-settings env config

packages/
└── cli/             # TypeScript CLI (Ink + yargs + openapi-fetch)
```

**Dependency rule**: Domain ← Application ← Infrastructure ← Presentation. Never import upward.

### The 4-Agent Pipeline
`User Query → Orchestrator → [Scout + Quant + Guardian] → Strategist → SSE stream to frontend`

1. **Scout**: Market research via x.ai Agent Tools + DuckDuckGo + pgvector RAG
2. **Quant**: Ledger queries (burn rate, net worth, Monte Carlo), Riskfolio-Lib, Cashflower
3. **Guardian**: Adversarial verifier — independently re-queries ledger to check Strategist's claims
4. **Strategist**: Synthesizes all outputs into formatted response; extract to `formatters.py` when `agent.py` exceeds ~300 lines

### Dual-layer verification with delayed answer output (LangGraph)

The LangGraph pipeline runs verification in two layers and **buffers the answer text** until both pass (or the revision budget is exhausted). User-visible SSE order is:

```
phase events → reasoning_delta → tool_call/tool_result
            → verification (guardian) → verification (ai_critic)
            → answer_delta × N (burst) → run_completed
```

- **Guardian** (deterministic, free): cheap pre-check — orphan FACT tokens, bare-number matching against `collected_facts`. Flags only, never blocks.
- **AI Critic** (LLM, `grok-4-1-fast-reasoning`): semantic audit — every standalone number must be attributable to a fact row. Strict on numeric misuse, lenient on tone. Can route back to `synthesis` with `critic_feedback`; capped by `ai_critic_max_revisions` (default 1).
- **Synthesis** (re-entry mode): when `revise_count > 0`, the rewrite uses `tool_choice="none"` and reuses `collected_facts` — no extra tool calls.
- **Streaming**: `SynthesisNodeService` writes to `state.pending_answer_chunks` instead of emitting `AnswerDeltaEvent`. Only `_finalize_node` bursts those chunks (in original order) immediately before `RunCompletedEvent`.
- **Failsafe**: any critic LLM failure → flagged-pass with a warning; the answer always ships.

Disable with `settings.ai_critic_enabled = False` to revert to legacy `synthesis → guardian → finalize`. Spec: [docs/superpowers/specs/2026-04-19-ai-critic-verification-node-design.md](docs/superpowers/specs/2026-04-19-ai-critic-verification-node-design.md).

### Frontend Layers (Feature-Sliced Design)

```
frontend/src/
├── pages/           # Route components (ChatPage, QuantPage, TransactionsPage, etc.)
├── components/      # Feature-scoped components + ui/ primitives
├── hooks/           # Custom hooks (useMarketData, etc.)
├── shared/          # API client, Zod schemas, openapi.json
├── App.tsx          # Root router + providers (GlobalNav renders HERE only)
└── main.tsx         # Entry point
```

**Key constraint**: `GlobalNav` and shared data providers (e.g., `useMarketData`) must be instantiated **only in `App.tsx`**, never duplicated in page components.

### Environment & Config
- Config file: `config/.env.local` (copy from `config/.env`)
- Key vars: `LLM_PROVIDER` (xai/gemini), `GROK_API_KEY`, `LEDGER_DB_DSN` (`postgresql://vestry:vestry_password@localhost:5434/vestry_ledger`)
- The `justfile` auto-loads `.env` via `set dotenv-load`

### Schema Sync Workflow
When backend Pydantic schemas change, regenerate frontend types:
```bash
just codegen-offline   # export OpenAPI JSON → generate schema.ts
```
Types land at `frontend/src/shared/api/schema.ts`.

### Observability
- **Logging**: `structlog` with JSON output; OpenTelemetry trace context injected
- **Tracing**: Jaeger UI at http://localhost:16686 (port 4317 gRPC collector)
- Start standalone Jaeger: `just jaeger-start`

## Key Conventions

### Python
- Async/await for all I/O; `asyncpg` for PostgreSQL
- Pydantic V2 with `ConfigDict(strict=True)` for API schemas
- Prompts split into `system.py` (runtime/LangFuse) and `synthesis.py` (registry) — keep them in sync when changing citation or format rules
- Financial floats always formatted: `:.1f` or `:.2f` (never raw floats like `3.758732...`)

### TypeScript / React
- TanStack Query for all server state
- `tabular-nums` (not `font-mono`) for dynamic financial numbers
- `useRef` for values accessed inside `setInterval` callbacks (avoids stale closure bugs)
- `useMemo` for derived data

### UI/Design
- **Swiss minimalism**: zinc grayscale palette, Inter Variable font
- Red/green semantic colors **only** for financial trend indicators — nowhere else
- No animations for simple state changes; no `uppercase`, no `tracking-wider`
- GlobalNav follows NYT editorial style (static ticker rotation, 5s interval)

### Git
- Separate commits by concern: backend fixes and frontend changes in distinct commits
- Prefer minimal targeted fixes over large rewrites
- For Linear/GitHub-synced work, keep the relevant Linear issue key (`VES-123`) in a release-scannable location: branch name, PR title/body, and especially the squash/merge commit title. Commit subjects can stay Conventional Commits-style, but release-tracked work should preserve the `VES-xxx` reference somewhere Linear's continuous release scan can see it.

### Debugging
- Trace the full data flow (frontend → backend → prompt → data) before proposing a fix
- Hypothesis-driven: write targeted logs at each layer, compare before/after
- When LLM output is wrong, check what context was actually injected into the prompt
- After deleting/renaming a symbol, `grep` all re-exports (`__init__.py`) to avoid `ImportError`

## Infrastructure

| Service | Container | Local Port |
|---------|-----------|------------|
| PostgreSQL 16 | `vestry-ledger-db` | 5434 |
| FastAPI | `vestry_brain` | 8000 |
| Jaeger UI | `vestry-jaeger` | 16686 |

Docker Compose file: `docker-compose.yml`. Services communicate on the internal `vestry-network` bridge.
