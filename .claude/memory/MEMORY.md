# Vestry Project Memory

## Project Identity
AI-powered personal finance system. Dual-Core: PostgreSQL ledger (deterministic) + framework-free Vestry Loop (probabilistic). v0.11.0 alpha.

## Key Commands
- Backend dev: `just dev` (port 8000)
- Frontend dev: `cd frontend && npm run dev` (port 5173)
- Full stack: `just start` / `just restart`
- Tests: `just test` | single: `just test tests/path/file.py::test_name`
- Lint/fmt: `just check` / `just fmt`
- Schema sync (after backend schema change): `just codegen-offline`
- DB console: `just db-cli`

## Architecture
- Clean Architecture: domain → application → infrastructure → presentation
- 4 agents: Scout (research), Quant (ledger/math), Guardian (verification), Strategist (synthesis)
- AI runtime: framework-free `SessionActor → TurnCoordinator → VestryLoop`
- Loop internals: run-owned `RunEventEmitter`, active-chain context assembly,
  dynamic `ModelToolLoop`, deterministic `AnswerVerifier`, and durable tool dedupe
- Ledger: PostgreSQL 16 on port 5434, async SQLAlchemy + Alembic
- Frontend: React 19, Vite, TanStack Query, Tailwind 4, Feature-Sliced Design
- GlobalNav + useMarketData: instantiated ONLY in App.tsx

## User Preferences
- Analysis before action — explain problem + plan before coding
- Separate git commits by concern (backend vs frontend, fix vs feature)
- Minimal targeted fixes, not large rewrites
- Chinese for complex conceptual explanations
- Present options with trade-offs before implementing
- Hypothesis-driven debugging: trace full data flow first

## Critical Patterns
- Financial floats: always `:.1f` or `:.2f` — never raw floats
- Dynamic numbers: `tabular-nums`, not `font-mono`
- `useRef` for interval callback values (stale closure fix)
- Strategist agent: extract to `formatters.py` when `agent.py` > ~300 lines
- Prompts: `system.py` (runtime) and `synthesis.py` (registry) must stay in sync
- After deleting a symbol: grep `__init__.py` re-exports to prevent ImportError

## UI Rules
- Swiss minimalism: zinc palette, Inter Variable font
- Red/green ONLY for financial trend indicators
- No animations, no `uppercase`, no `tracking-wider`
- GlobalNav: NYT editorial style, 5s ticker rotation
