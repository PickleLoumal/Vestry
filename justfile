# Load .env file automatically
set dotenv-load

# Default goal
default:
    @just --list

# Start the development server (hot reload)
dev:
    uvicorn vestry.presentation.app:app --reload --port 8000

# Start Vestry CLI (interactive REPL with /book, /query slash commands)
cli:
    npm --prefix packages/cli run dev --

# Build TypeScript CLI bundle
cli-build:
    npm --prefix packages/cli run build

# Link CLI locally for global `vestry` usage
cli-link: cli-build
    npm --prefix packages/cli link

# Run all tests
test:
    pytest tests/ -v

# Run tests with coverage
coverage:
    pytest tests/ --cov=vestry --cov-report=term-missing

# Format code and sort imports
fmt:
    ruff format .
    ruff check --fix .

# Lint code (check only, no changes)
check:
    python scripts/check_repo_hygiene.py
    ruff check .
    ruff format --check .

# Fail when local secrets, snapshots, or tool artifacts drift back into repo root
repo-hygiene:
    python scripts/check_repo_hygiene.py

# Clean up cache files
clean:
    rm -rf .pytest_cache .ruff_cache .coverage
    find . -type d -name "__pycache__" -exec rm -rf {} +

# Install dependencies in virtual environment
install:
    . venv/bin/activate && pip install -r requirements.txt

# Install frontend dependencies from the lockfile
install-frontend:
    npm ci --prefix packages/runtime-contracts
    npm ci --prefix packages/telemetry
    cd frontend && npm ci --legacy-peer-deps

# Full setup: create venv and install dependencies
setup:
    python3 -m venv venv
    . venv/bin/activate && pip install -r requirements.txt
    @echo "Setup complete. To activate: source venv/bin/activate"

# Show current environment info
info:
    @echo "Python: $(python --version)"
    @echo "Pip: $(pip --version)"
    @echo "Just: $(just --version)"

# Generate frontend types from OpenAPI schema
# Option 1: From running server (requires `just dev` in another terminal)
codegen:
    cd frontend && npm run codegen
    @echo "✅ Frontend types generated from OpenAPI schema"

# Option 2: Export OpenAPI schema to file (no server required)
openapi-export:
    . venv/bin/activate && python scripts/export_openapi_clean.py > frontend/src/shared/api/openapi.json
    @echo "✅ OpenAPI schema exported to frontend/src/shared/api/openapi.json"

# Option 3: Generate types from local file
codegen-local:
    cd frontend && npx openapi-typescript src/shared/api/openapi.json -o src/shared/api/schema.ts
    @echo "✅ Frontend types generated from local OpenAPI schema"

# Full codegen workflow (export + generate)
codegen-offline: openapi-export codegen-local

# Generate frontend documentation (outputs to second_brain/)
doc-frontend:
    cd frontend && npx typedoc src --entryPointStrategy expand --out ../second_brain/frontend/api --plugin typedoc-plugin-markdown
    python scripts/fix_typedoc_refs.py
    cd frontend && npx skott src/main.tsx --tsconfig=tsconfig.app.json --displayMode=raw > ../second_brain/static/graphs/frontend_deps.json

# Generate backend documentation and graph (outputs to second_brain_site/)
doc-backend:
    python scripts/build_graph.py
    mkdocs build

# Serve documentation locally (port 8002)
doc-serve:
    mkdocs serve -a 127.0.0.1:8002

# Generate all documentation
doc-all: doc-frontend doc-backend

# =====================================================
# Docker Commands
# =====================================================

# Build all Docker images
docker-build:
    docker-compose build

# Build and start all services
docker-up:
    docker-compose up -d --build

# Start services without rebuilding
docker-start:
    docker-compose up -d

# Stop all services
docker-stop:
    docker-compose down

# Ledger DB uses official Postgres image (no custom build)
docker-build-ledger:
    @echo "ledger_db uses postgres:16-alpine (no image build required)"

# Rebuild only the vestry_brain image
docker-build-brain:
    docker-compose build vestry_brain

# View logs (all services)
docker-logs:
    docker-compose logs -f

# View logs for vestry_brain only
docker-logs-brain:
    docker-compose logs -f vestry_brain

# View logs for ledger_db only
docker-logs-ledger:
    docker-compose logs -f ledger_db

# View logs for Jaeger only
docker-logs-jaeger:
    docker-compose logs -f jaeger

# Format JSON logs for better readability
format-logs:
    python scripts/format_logs.py

# View formatted logs from docker (requires docker-logs running in another terminal)
# Or: docker-compose logs -f | just format-logs
docker-logs-formatted:
    docker-compose logs -f | python scripts/format_logs.py

# Start only Jaeger (for local development without Docker Compose)
jaeger-start:
    docker stop jaeger vestry-jaeger 2>/dev/null || true
    docker rm jaeger vestry-jaeger 2>/dev/null || true
    docker run -d --name vestry-jaeger \
      -p 16686:16686 \
      -p 4317:4317 \
      -p 4318:4318 \
      -e COLLECTOR_OTLP_ENABLED=true \
      jaegertracing/all-in-one:latest
    @echo "✅ Jaeger started. UI: http://localhost:16686"

# Stop Jaeger (standalone)
jaeger-stop:
    docker stop jaeger vestry-jaeger 2>/dev/null || true
    docker rm jaeger vestry-jaeger 2>/dev/null || true
    @echo "✅ Jaeger stopped"

# Clean up any conflicting Jaeger containers
jaeger-cleanup:
    docker stop jaeger vestry-jaeger 2>/dev/null || true
    docker rm jaeger vestry-jaeger 2>/dev/null || true
    @echo "✅ Cleaned up conflicting Jaeger containers"

# Full Docker rebuild (clean + build + start)
docker-rebuild:
    docker-compose down
    docker-compose build --no-cache
    docker-compose up -d

# Restart a specific service (e.g., just docker-restart vestry_brain)
docker-restart service:
    docker-compose restart {{service}}

# =====================================================
# Database Commands (PostgreSQL)
# =====================================================

# Connect to PostgreSQL CLI
db-cli:
    docker exec -it vestry-ledger-db psql -U vestry -d vestry_ledger

# Connect to the runtime PostgreSQL database
db-cli-rag:
    docker exec -it vestry-runtime-db psql -U vestry -d vestry_rag

# Snapshot both DBs (ledger + rag) to data-snapshots/<UTC ts>/ + update 'latest' symlink
db-snapshot:
    bash scripts/db-snapshot.sh

# Restore both DBs from data-snapshots/latest/ (or pass an explicit snapshot dir)
# Will prompt before overwriting non-empty databases unless FORCE=1.
db-restore *args:
    bash scripts/db-restore.sh {{args}}

# =====================================================
# Relocate (move SSD to another machine)
# =====================================================

# Run on the OLD/current machine before unplugging the SSD.
# Creates a complete snapshot: ledger DB, RAG/session/memory DB, env files,
# local uploads, and legacy Chroma data. Verifies dump readability and proves
# source DB row counts did not change during backup.
ssd-backup:
    bash scripts/vestry-ssd-migration.sh backup

# Run on the NEW machine after plugging in the SSD.
# Restores and overwrites local Vestry state from data-snapshots/latest, then
# verifies restored DB counts against the snapshot manifest. Set FORCE=1 to
# skip the overwrite prompt.
ssd-restore *args:
    bash scripts/vestry-ssd-migration.sh restore {{args}}

# Backward-compatible alias for the old relocate command.
relocate: ssd-backup
    @echo ""
    @echo "Next: 'docker compose down' (or 'just docker-stop'), then eject the SSD."

# Backward-compatible alias for the old unpack command.
unpack *args:
    @just ssd-restore {{args}}
    @echo ""
    @echo "Unpack complete. Bring up the rest with 'docker compose up -d' if needed."

# Reset database (WARNING: destroys all data)
db-reset:
    docker-compose down -v
    docker-compose up -d ledger_db
    @echo "⏳ Waiting for database to initialize..."
    sleep 10
    docker-compose up -d

# =====================================================
# Desktop app (Electron + local Python sidecar)
# =====================================================

# One-time desktop setup: pgembed wheel + required contrib + Electron deps
vestry-setup:
    . venv/bin/activate && pip install pgembed
    just vestry-pg-contrib
    cd desktop && npm install
    @echo "✅ Desktop deps installed. Run 'just vestry' to launch."

# Install pg_trgm + pgcrypto into the venv pgembed tree (required for just vestry)
vestry-pg-contrib:
    . venv/bin/activate && bash desktop/scripts/install-pg-contrib.sh "$(python -c 'import pgembed, pathlib; print(pathlib.Path(pgembed.__file__).resolve().parent / "pginstall/bin/pg_config")')" pg_trgm pgcrypto

# Build the renderer bundle in local_app mode for packaged/static desktop runs
vestry-build-ui:
    cd frontend && npm run build:desktop

# One-click launch the desktop app in dev mode (Vite HMR + Electron shell)
vestry:
    cd desktop && npm run dev

# Package a distributable .dmg (assembles resources, then electron-builder)
vestry-dist:
    cd desktop && npm run prepare:resources && npm run dist

# Import web-dev Docker data (ledger + RAG + uploads) into the desktop app DB.
# Quit the desktop app first; this REPLACES the local desktop databases.
vestry-import-data:
    . venv/bin/activate && python scripts/desktop_import_webdev.py

# Completely reset the fixed local onboarding test account; flags are forwarded.
# Example: just reset-onboarding --dry-run
reset-onboarding *args:
    . venv/bin/activate && python scripts/reset_onboarding.py {{args}}

# Reset the dedicated CSV-import test account while preserving its user/ledger shell.
# Preview first: just reset-csv --dry-run
reset-csv *args:
    . venv/bin/activate && python scripts/reset_csv.py {{args}}

start:
    ./start.sh all

# Restart all services (kill existing + fresh start with Vite HMR)
restart:
    ./start.sh restart

# Stop all dev services
stop:
    ./start.sh stop
