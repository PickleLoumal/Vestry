# Vestry Desktop (macOS)

Electron shell that runs the full Vestry stack **locally**: one Python
sidecar process hosts embedded PostgreSQL, applies Alembic
migrations, serves the FastAPI API, and statically hosts the built React
frontend — all bound to `127.0.0.1`. The renderer loads
an ephemeral `http://127.0.0.1:<port>/` origin in packaged builds, so
cookies/SSE/WebSockets stay same-origin without trusting other localhost
services. In dev, Electron loads the Vite renderer server and uses the fixed
sidecar port required by its proxy.

```
Electron main ──spawn──▶ python -m vestry.desktop.serve
                          ├─ embedded PostgreSQL (127.0.0.1:5842, pgdata in app home)
                          ├─ alembic upgrade head
                          ├─ FastAPI (127.0.0.1:<ephemeral port>)
                          └─ SPA static hosting (frontend/dist)
```

Data home: `~/Library/Application Support/Vestry` (packaged) or
`Vestry-Dev` (dev runs). Contains `pgdata/`, `uploads/`, `session_secret`,
`pg_password`, `postgres.log`.

## Architecture decisions

- **Local-first storage**: ledger + runtime PostgreSQL, file memories and uploads live on the
  user's machine. AI, search, and market-data requests send the prompt and
  context needed for the user-requested operation to the selected provider.
  `VESTRY_RUNTIME_MODE=local_app` drives the existing backend/frontend
  local-app behavior.
- **BYOK AI**: users paste their own xAI / Gemini / Z.ai / DeepSeek / Qwen keys in
  Profile → "AI provider keys". Keys are encrypted in the local database
  with an installation key stored in the permission-restricted app data
  directory; the renderer can never read them back.
- **Supabase = auth/license**: login and access verification use Supabase Auth;
  manual feedback is sent directly from the renderer to Sentry;
  the 30-day local session
  cookie plus the 14-day license grace window keep the app usable offline.
- **AGPL-3.0**: see repo-root `LICENSE` and `THIRD_PARTY_NOTICES.md`
  (OpenBB is AGPL — the project license follows it).

## Dev workflow

One-time setup:

```bash
# 1. Backend venv needs the embedded-postgres wheel (Python 3.13+: pgembed, not pgserver)
source ../venv/bin/activate && pip install pgembed
just vestry-pg-contrib

# 2. Desktop shell deps
npm install

# 3. Optional static renderer build for packaged/static checks
cd ../frontend && npm run build:desktop
```

Run the complete development app from the repository root:

Configure the renderer project's public DSN in `frontend/.env.local` before
testing feedback:

```dotenv
VITE_SENTRY_DSN=<vestry-renderer public DSN>
VITE_SENTRY_ENVIRONMENT=development
```

Vite reads this file for the renderer. The repository-root `SENTRY_AUTH_TOKEN`
is only for management/API access and does not configure event ingestion.
Desktop/sidecar DSNs in `desktop/config/app-config.json` configure their own
processes, not the renderer. Do not use either of those DSNs for renderer
feedback. Release CI supplies and validates `VITE_SENTRY_DSN` separately.

```bash
just vestry
```

This is the normal Electron + Vite + Python sidecar + embedded PostgreSQL
development path. From `desktop/`, the underlying shell can also be started
directly:

```bash
npm run dev        # Vite renderer HMR + tsup --watch + Electron
```

Useful env overrides (dev):

- `VESTRY_PYTHON` — python interpreter (default `<repo>/venv/bin/python`)
- `VESTRY_PG_BIN` — PostgreSQL bin dir (default: resolved from the `pgembed` wheel)
- `VESTRY_DESKTOP_RENDERER_PORT` — Vite renderer port (default `5173`)
- `VESTRY_DESKTOP_RENDERER_HOST` — Vite renderer host (default `localhost`)
- `VESTRY_DESKTOP_RENDERER_PATH` — initial desktop route (default `/overview`)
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
instead; the base wheel bundles PostgreSQL 17. `just vestry-pg-contrib`
then compiles `pg_trgm` and `pgcrypto` into that same tree so archive checksums
can use `public.digest`.

Backend logs: `~/Library/Logs/<app>/vestry-backend.log` plus
`postgres.log` inside the data home. The sidecar can also be run
standalone without Electron:

```bash
python -m vestry.desktop.serve --home /tmp/vestry-scratch \
  --static ../frontend/dist
```

`--no-embedded-pg` skips embedded PostgreSQL and uses whatever
`LEDGER_DB_LOCAL_DSN` / `RUNTIME_DB_LOCAL_DSN` are already exported (Docker
dev database escape hatch).

## Packaging

```bash
brew install micromamba
npm run prepare:resources   # assembles resources/{backend,python,frontend,pg,.dylibs}
npm run dist                # electron-builder → release/Vestry-<ver>-<arch>.dmg
```

`prepare-resources.sh` downloads a checksum-verified
python-build-standalone runtime (relocatable CPython), installs
`requirements-runtime.lock`, extracts PostgreSQL and the loader-relative
`.dylibs` from the pinned `pgembed` wheel, compiles `pg_trgm` and `pgcrypto`
into that tree, rebuilds the frontend in `local_app` mode, and rsyncs the
backend source. Unused extensions, including vector, are removed. Everything ships in `Resources/` outside the asar so binaries
stay executable.

PDF support ships `Resources/pdf` using the exact Poppler conda-forge package
closure from OpenAI primary-runtime 26.1104.22356. `pdf-runtime-osx-arm64.lock`
records artifact URLs and SHA-256; micromamba installs the explicit lock without
solving dependencies. Relative wrappers match the upstream native runtime.
The runtime cache key includes this lock. Host Homebrew PDF libraries are no
longer copied into releases. The normal desktop signer signs native files;
runtime verification exercises Python extraction and Poppler rendering,
including a Chinese CMap page rendered through the existing PDFium CLI.
The CJK choice is an explicit deviation: upstream Poppler retains its build
CMap path after relocation. PDFium supplies its own CMaps; no automatic OCR
or private PDF parser is introduced. The unchanged OpenAI PDF plugin lives in
`vestry/runtime/skills/library/pdf/upstream.md`; its host binding uses
`analysis_exec` and `view_image`.

Release builds are signed with Developer ID, hardened-runtime enabled, and
notarized. The `Desktop Beta` workflow fails closed when its signing,
notarization, renderer, app-config, or Sentry secrets are missing. See
`RELEASE_RUNBOOK.md` for the tag-driven beta rollout, N-1 → N update drill,
and rollback procedure.

## Backups and migrations

- Before upgrading an existing installation to new Alembic heads, the sidecar
  creates and verifies a local snapshot. A failed snapshot blocks migration and
  startup rather than risking an unprotected schema change.
- Settings → Privacy & diagnostics can export or restore a passphrase-encrypted
  `.vestrybackup` containing both databases, uploads, automations, and the local
  provider-key encryption material. Restore validates the archive first and
  automatically rolls back from a safety snapshot if it fails.
- Local pre-migration snapshots retain the newest five copies. Portable exports
  are retained wherever the user saves them.

## Updates & license

- `electron-updater` checks the public `PickleLoumal/Vestry-Releases` GitHub Releases beta
  channel when `updates.enabled=true`. Beta manifests support staged rollout;
  downloaded updates install on quit, with an explicit restart prompt when
  ready.
- License validation (`desktop/src/license.ts`): online Supabase check
  refreshes a cached entitlement; offline the app keeps working for
  `license.graceDays` (default 14). Enforcement is off until
  `license.enforce=true` — source builds always run free.
