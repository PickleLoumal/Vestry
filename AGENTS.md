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
4. Start backend: `uvicorn vestry.presentation.app:app --reload --host 0.0.0.0 --port 8000 &`
5. Start frontend: `cd frontend && npx vite --host 0.0.0.0 --port 5173 &`

### Auth

All API endpoints require an `Authorization: Bearer <token>` header. In dev mode (no `VESTRY_API_TOKEN` env var), any token value works — e.g. `Bearer dev-token`.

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
- **Git staging:** When they ask to commit only “this round” of work, `git add` just those paths; they may use `git reset --soft` to the parent commit and recommit with the supplied message.

## Learned Workspace Facts

- In `ThinkingBlock.tsx`, hooks must not run after conditional early returns; a `useMemo` placed below `if (!hasContent && !isComplete) return ...` once caused a full white screen after sending a chat message (Rules of Hooks violation).
- If the chat “Thinking” shimmer appears to stall mid-sweep, inspect `ThinkingBlock` (motion `key`, stage label churn, CSS easing) before assuming the SSE or backend failed.
