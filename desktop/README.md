# Vestry Desktop (macOS)

Electron shell that runs the full Vestry stack **locally**: one Python
sidecar process hosts embedded PostgreSQL (pgvector), applies Alembic
migrations, serves the FastAPI API, and statically hosts the built React
frontend — all bound to `127.0.0.1`. The renderer loads
`http://127.0.0.1:8642/`, so cookies/SSE/WebSockets behave exactly like
the web app behind the Vite proxy. In dev, Electron loads the Vite renderer
server instead and proxies API/WebSocket traffic to the same sidecar port.

```
Electron main ──spawn──▶ python -m vestry.desktop.serve
                          ├─ embedded PostgreSQL (127.0.0.1:5842, pgdata in app home)
                          ├─ alembic upgrade head
                          ├─ FastAPI (127.0.0.1:8642)
                          └─ SPA static hosting (frontend/dist)
```

Data home: `~/Library/Application Support/Vestry` (packaged) or
`Vestry-Dev` (dev runs). Contains `pgdata/`, `uploads/`, `session_secret`,
`pg_password`, `postgres.log`.

## Architecture decisions

- **Local-first**: ledger + RAG PostgreSQL run on the user's machine;
  nothing product-related goes to a server. `VESTRY_RUNTIME_MODE=local_app`
  drives the existing backend/frontend local-app behavior.
- **BYOK AI**: users paste their own xAI / Gemini / Z.ai / Voyage keys in
  Profile → "AI provider keys". Keys are encrypted with `safeStorage`
  (macOS Keychain) and injected into the sidecar environment; the
  renderer can never read them back.
- **Supabase = auth/license only**: login uses Supabase (when configured
  in `config/app-config.json`); the 30-day local session cookie plus the
  14-day license grace window keep the app usable offline.
- **AGPL-3.0**: see repo-root `LICENSE` and `THIRD_PARTY_NOTICES.md`
  (OpenBB is AGPL — the project license follows it).

## Dev workflow

One-time setup:

```bash
# 1. Backend venv needs the embedded-postgres wheel (Python 3.13+: pgembed, not pgserver)
source ../venv/bin/activate && pip install pgembed

# 2. Desktop shell deps
npm install

# 3. Optional static renderer build for packaged/static checks
cd ../frontend && npm run build:desktop
```

Run:

```bash
npm run dev        # Vite renderer HMR + tsup --watch + Electron
```

Useful env overrides (dev):

- `VESTRY_PYTHON` — python interpreter (default `<repo>/venv/bin/python`)
- `VESTRY_PG_BIN` — PostgreSQL bin dir (default: resolved from the `pgembed` wheel)
- `VESTRY_DESKTOP_RENDERER_PORT` — Vite renderer port (default `5173`)
- `VESTRY_DESKTOP_RENDERER_HOST` — Vite renderer host (default `localhost`)
- `VESTRY_DESKTOP_RENDERER_PATH` — initial desktop route (default `/quant`)
- `VESTRY_DESKTOP_API_PORT` — local sidecar API port and Vite proxy target (default `8642`)

### Development sidecar reuse

Electron restarts from `tsup --watch` attach to the existing API only when
`/health` reports a matching sidecar protocol, desktop build ID, and API route
fingerprint. A healthy but outdated process is replaced before the renderer is
loaded; an unrelated service occupying the port is never killed.

The long-lived development sidecar runs Uvicorn's reloader. Python changes
restart the API worker while the supervisor retains the `8642` listener, so
Vite does not lose its proxy target during ordinary backend edits. `dev.sh`
owns the complete development session and reaps the detached sidecar only when
that session exits.

`pgserver` does not ship wheels for Python 3.13+. Use `pip install pgembed`
instead; the base wheel bundles PostgreSQL 17 and pgvector.

Backend logs: `~/Library/Logs/<app>/vestry-backend.log` plus
`postgres.log` inside the data home. The sidecar can also be run
standalone without Electron:

```bash
python -m vestry.desktop.serve --home /tmp/vestry-scratch \
  --static ../frontend/dist
```

`--no-embedded-pg` skips embedded PostgreSQL and uses whatever
`LEDGER_DB_LOCAL_DSN` / `RAG_DB_LOCAL_DSN` are already exported (Docker
dev database escape hatch).

## Packaging

```bash
npm run prepare:resources   # assembles resources/{backend,python,frontend,pg}
npm run dist                # electron-builder → release/Vestry-<ver>.dmg
```

`prepare-resources.sh` downloads python-build-standalone (relocatable
CPython), installs `requirements.txt` + the extra runtime deps into it,
extracts PostgreSQL + pgvector from the `pgembed` wheel, rebuilds the
frontend in `local_app` mode, and rsyncs the backend source. Everything
ships in `Resources/` outside the asar so binaries stay executable.

MVP builds are **unsigned** (`identity: null` in `electron-builder.yml`):
right-click → Open on first launch. Before public release, join the
Apple Developer Program, remove `identity: null`, and provide
`APPLE_ID` / `APPLE_APP_SPECIFIC_PASSWORD` / `APPLE_TEAM_ID` for
notarization.

## Updates & license

- `electron-updater` checks GitHub Releases when
  `updates.enabled=true` in `config/app-config.json` and the `publish`
  owner/repo in `electron-builder.yml` are real.
- License validation (`desktop/src/license.ts`): online Supabase check
  refreshes a cached entitlement; offline the app keeps working for
  `license.graceDays` (default 14). Enforcement is off until
  `license.enforce=true` — source builds always run free.
