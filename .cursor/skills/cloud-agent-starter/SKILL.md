# Cloud Agent Starter Skill

Use this when a Cloud agent needs the shortest path from "fresh repo" to "running and testable" in Vestry.

## What to read first

1. `AGENTS.md` - Cloud-specific startup order and gotchas.
2. `CLAUDE.md` - command reference and architecture map.
3. This skill - the practical fast path.

## First 5 minutes

### 1) Reuse the existing Python env when possible

- If `venv/` already exists, reuse it.
- If it does not:
  - `python3 -m venv venv`
  - `source venv/bin/activate`
  - `pip install -r requirements.txt`
  - `pip install -e .`
- If `frontend/node_modules` is missing:
  - `cd frontend && npm install`
  - If npm stops on a `typedoc`/`typescript` peer conflict, retry with `cd frontend && npm install --legacy-peer-deps`
- If `packages/cli/node_modules` is missing:
  - `cd packages/cli && npm install`

Why both installs: this repo's `requirements.txt` does not cover every runtime dependency, while `pyproject.toml` carries additional packages used by the backend.

### 2) Understand "login" before testing anything

There is no browser login flow you need to complete first.

- The backend uses `Authorization: Bearer <token>` headers.
- If `VESTRY_API_TOKEN` is unset, normal API routes accept any bearer token in dev mode. Use `dev-token`.
- Admin routes are stricter. Set `VESTRY_API_TOKEN=dev-token` before testing destructive/admin flows.
- The frontend falls back to `vestry-dev-token` and `http://127.0.0.1:8000` if local storage is empty.
- The packaged CLI falls back to token `dev` for localhost APIs.

### 3) Treat env toggles as the repo's "feature flags"

This repo does not use a hosted feature-flag system. The practical toggles live in env/config.

The ones Cloud agents usually care about:

- `LLM_PROVIDER=xai|gemini`
- `XAI_SEARCH_ENABLED=true|false`
- `XAI_X_SEARCH_ENABLED=true|false`
- `XAI_INLINE_CITATIONS_ENABLED=true|false`
- `XAI_AGENTIC_MODE=true|false`
- `OTEL_EXPORTER_OTLP_ENDPOINT=` (unset it if telemetry noise is distracting)

Rules of thumb:

- Do not invent fake API keys.
- If an external service is unavailable, disable the dependent toggle or switch to tests/mocks.
- Jaeger is optional.
- The pgvector/RAG Postgres on port `5433` is optional; chat can still boot, but memory/RAG surfaces degrade.

## Common bootstrap

### Docker + database

If Docker is not available yet:

- `sudo dockerd &>/tmp/dockerd.log &`
- If needed: `chmod 666 /var/run/docker.sock`

Then start the ledger DB:

- `docker compose up -d ledger_db`
- Wait until healthy: `docker inspect -f '{{.State.Health.Status}}' vestry-ledger-db`

### Migrations

- `source venv/bin/activate && alembic upgrade head`

### Start the app

Before starting a dev server, check whether `8000` or `5173` is already in use and reuse the running process instead of starting a duplicate.

Backend:

- `source venv/bin/activate && uvicorn vestry.presentation.app:app --reload --host 0.0.0.0 --port 8000`

Frontend:

- `cd frontend && npm run dev -- --host 0.0.0.0 --port 5173`

One-command helpers:

- `just start`
- `just restart`
- `just stop`

### First smoke check

- `curl -H "Authorization: Bearer dev-token" http://127.0.0.1:8000/health`

Expected result: JSON with `status` and `ledger_db_ok`.

## Area: Backend / API

Use this when changing FastAPI routers, schemas, dependencies, services, or ledger repositories.

### Run

- Ensure `ledger_db` is running.
- Run migrations.
- Start the backend on `8000`.
- Open docs at `http://127.0.0.1:8000/docs`.

### Practical smoke tests

- Health: `curl -H "Authorization: Bearer dev-token" http://127.0.0.1:8000/health`
- Router smoke with auth header:
  - `curl -H "Authorization: Bearer dev-token" http://127.0.0.1:8000/categories/<id>`

### Good targeted tests

- Transaction/router contracts:
  - `pytest tests/test_transaction_journal_router.py -q`
- Chat/frontend API contract wiring:
  - `pytest tests/test_frontend_chat_api_wiring.py -q`
- Admin/OpenAPI/export wiring:
  - `pytest tests/test_cli_migration_admin_api.py -q`

### Notes

- Prefer targeted `pytest` over `just test` unless you actually need the whole suite.
- If you changed Pydantic/OpenAPI schemas, run codegen for frontend/CLI consumers.

## Area: Frontend / Web app

Use this when changing React pages, components, hooks, or generated API client wiring.

### Run

- Start the backend first.
- Start Vite on `5173`.
- The root route `/` is a landing page; use `/chat` for the main app.

### Set API URL + token in the browser

If the app is pointing at the wrong backend, set these in DevTools:

- `localStorage.setItem('vestry_api_url', 'http://127.0.0.1:8000')`
- `localStorage.setItem('vestry_api_token', 'dev-token')`

Refresh after changing them.

### Practical manual workflow

1. Open `http://127.0.0.1:5173/chat`.
2. Confirm the page loads instead of the landing page.
3. Send a short prompt.
4. Watch the Network tab and verify requests include `Authorization: Bearer ...`.
5. Watch backend logs while the stream is active.

### Good targeted tests

- Chat page interaction test:
  - `cd frontend && npm run test -- src/pages/ChatPage/ChatPage.test.tsx`

### Notes

- If you touched `.tsx`, `.css`, or other visible UI, do a real browser pass and record a short demo.
- If the change was only backend schema/API shape, run codegen before judging frontend failures.
- If `ChatPage.test.tsx` fails in a fresh Cloud env with `Cannot find module '@testing-library/dom'`, install it once with `cd frontend && npm install --no-save @testing-library/dom --legacy-peer-deps` and rerun the test.
- `cd frontend && npm run lint` currently reports a large pre-existing backlog, so do not use it as your first-pass smoke test.

## Area: Agents / Chat / Streaming

Use this when changing agent orchestration, stream chunks, provider selection, or prompt/runtime wiring.

### Fast path

- Start backend + frontend.
- Open `/chat`.
- Use a short prompt that should stream quickly.
- Confirm the transcript updates while the request is in flight.

### Provider/toggle workflow

- Set `LLM_PROVIDER` to the provider you actually have credentials for.
- If social/X search is creating noise, set `XAI_X_SEARCH_ENABLED=false`.
- If you only need local contract testing, use the targeted tests below instead of live provider calls.

### Good targeted tests

- Backend/frontend chat contract:
  - `pytest tests/test_frontend_chat_api_wiring.py -q`
- Frontend streaming behavior:
  - `cd frontend && npm run test -- src/pages/ChatPage/ChatPage.test.tsx`

### Notes

- Missing RAG DB on `5433` degrades memory/history features but should not block basic startup.
- Missing Jaeger only affects telemetry export noise.
- If the frontend stream test complains about `@testing-library/dom`, use the one-off install from the Frontend section and rerun.

## Area: CLI (`packages/cli`)

Use this when changing the TypeScript CLI, auth/config behavior, or HTTP client wiring.

### Run

- Dev mode: `npm --prefix packages/cli run dev -- ...`
- Interactive shortcut: `just cli`

### Configure auth once

- `npm --prefix packages/cli run dev -- auth set --api-url http://127.0.0.1:8000 --token dev-token`
- `npm --prefix packages/cli run dev -- auth show`

The CLI stores config in `~/.config/vestry/config.json`.

### Practical testing workflow

No-backend smoke:

- `npm --prefix packages/cli run dev -- auth show`

Backend-backed smoke:

- `npm --prefix packages/cli run dev -- -p "Summarize my finances" --api-url http://127.0.0.1:8000 --token dev-token`

### Good targeted tests

- `pytest tests/test_cli_migration_admin_api.py -q`

### Notes

- Use `auth show` first if the CLI seems pointed at the wrong server.
- Headless `-p` mode needs a running backend and working provider configuration.

## Area: Database / migrations / admin / schema sync

Use this when changing SQLAlchemy models, Alembic migrations, admin routes, or generated API contracts.

### Run

- Start `ledger_db`.
- Apply migrations:
  - `source venv/bin/activate && alembic upgrade head`
- Open a DB shell if needed:
  - `docker exec -it vestry-ledger-db psql -U vestry -d vestry_ledger`

### Admin safety workflow

- Set `VESTRY_API_TOKEN=dev-token`
- Prefer dry-run paths first
- Expect some admin flows to require `X-Vestry-Admin-Confirm`

### Schema/codegen workflow

Backend schema changed, backend not running:

- `just codegen-offline`

Backend schema changed, backend already running:

- `cd frontend && npm run codegen`

### Good targeted tests

- OpenAPI/admin export coverage:
  - `pytest tests/test_cli_migration_admin_api.py -q`
- Transaction API contract coverage:
  - `pytest tests/test_transaction_journal_router.py -q`

## Testing strategy cheatsheet

- Backend-only change -> `curl` smoke + targeted `pytest`
- Frontend/UI change -> targeted frontend test + manual browser pass
- Chat/streaming change -> backend contract test + frontend streaming test + manual `/chat` pass
- Schema change -> codegen + at least one consumer test
- Do not start with `just test` unless you need broad coverage

## When you discover new runbook knowledge

Update this skill immediately when you learn a repeatable Cloud workflow trick.

Keep the update disciplined:

1. Put the new tip in the exact area it applies to.
2. Prefer concrete commands, ports, env vars, and test files.
3. Record the fallback, not just the happy path, if the workflow is flaky.
4. Delete stale advice when a command or assumption stops being true.
5. Only write down workarounds you actually verified.
