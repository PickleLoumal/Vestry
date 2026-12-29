# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Vestry** is an AI-powered personal finance intelligence system. Its core premise is a **Dual-Core Architecture** that separates deterministic financial calculations (PostgreSQL ledger) from probabilistic LLM reasoning (the framework-free Vestry Loop) to prevent AI hallucinations on numbers.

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
- **Core B (Probabilistic)**: framework-free Vestry Loop that coordinates multi-model reasoning *about* ledger data but never invents numbers.

### Backend Layers (Clean Architecture)

```
vestry/
├── domain/          # Entities + interfaces (no external deps)
├── application/     # Business logic and use-case services
├── infrastructure/  # LLM clients, runtime persistence, market data, DB adapters
├── ledger/          # PostgreSQL subsystem (models, repositories, db.py)
├── agents/          # 4-agent family: Scout, Quant, Guardian, Strategist
├── runtime/         # Vestry Loop, turn coordination, sessions, events, providers, context assembly
├── orchestrator/    # Tool contracts, registry, policy, scheduling, runtime prompts
├── presentation/    # FastAPI app, routers, Pydantic schemas
├── prompts/         # Agent system prompts (runtime vs. registry split)
└── config.py        # Pydantic-settings env config

packages/
└── cli/             # TypeScript CLI (Ink + yargs + openapi-fetch)
```

**Dependency rule**: Domain ← Application ← Infrastructure ← Presentation. Never import upward.

### Vestry Loop and typed attribution

`SessionActor → TurnCoordinator → VestryLoop → context assembly → ModelToolLoop → AnswerVerifier → finalize`

Canonical ownership invariants and the pinned Codex → grok-build → Hermes
reference hierarchy live in `docs/architecture/vestry-loop.md`.

1. **Turn ownership**: `SessionActor` serializes one active turn per session,
   persists structural events before fan-out, and durably batches high-frequency
   reasoning; `TurnCoordinator` owns admission, tenant scopes, permission
   continuation, and post-turn work.
2. **Execution**: `VestryLoop` owns one cancellable turn task. Skill matching
   and context assembly precede the dynamic `ModelToolLoop`. The knowledge wiki injects
   its compact topic index separately and exposes linked memory tools, including on direct turns.
3. **Context**: provider input is assembled from committed events on the active
   branch. `vestry/memories` owns incremental topic maintenance, source-linked knowledge and history reads;
   vector retrieval is removed. Historical calls retain their matching outputs.
4. **Tools** publish run-scoped `EvidenceObservation` records with revisioned
   sources and exact `Decimal` quantity identities. The durable intent frontier
   and tool-execution ledger decide execute/replay/uncertain so completed side
   effects are not repeated.
5. **Compilation and verification** resolve current-turn value/citation aliases
   into one typed `AnswerDocument + AttributionGraphSnapshot`. `AnswerVerifier`
   deterministically validates identities, source revisions, spans, quantities,
   formulas, and coverage; integrity failures fail closed.
6. **Publication**: one run-owned `RunEventEmitter` assigns the run ID, gap-free
   sequence, and terminal event. Finalize emits one `AnswerDocumentEvent` and one
   terminal event; producers never restamp envelopes.
7. **Semantic checking** runs only in the asynchronous shadow evaluator. It
   measures claim support, contradiction, citation necessity, coverage, and
   evidence quality without mutating the live answer graph or delaying delivery.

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
- Follow [AGENTS.md](AGENTS.md) and the [Git handoff](.agents/skills/vestry-workflow/release-handoff.md). Use [ROADMAP.md](ROADMAP.md) for milestones and acceptance decisions.
- Keep each behavior and its regression tests in one reviewable slice. Use Conventional Commits with a blank line and bullet paragraphs when a commit is requested. Preserve unrelated hunks and verify the committed range.
- Use the [desktop release runbook](desktop/RELEASE_RUNBOOK.md) for release verification and recovery. Git, testing and release require no external task service.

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
