# Load .env file automatically
set dotenv-load

# Default goal
default:
    @just --list

# Start the development server (hot reload)
dev:
    uvicorn vestry.presentation.app:app --reload --port 8000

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
    ruff check .
    ruff format --check .

# Clean up cache files
clean:
    rm -rf .pytest_cache .ruff_cache .coverage
    find . -type d -name "__pycache__" -exec rm -rf {} +

# Install dependencies in virtual environment
install:
    . venv/bin/activate && pip install -r requirements.txt

# Install frontend dependencies with mirror registry
install-frontend:
    cd frontend && npm config set registry https://registry.npmmirror.com && npm install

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
    . venv/bin/activate && python -c "from vestry.presentation.app import app; import json; print(json.dumps(app.openapi(), indent=2))" > frontend/src/shared/api/openapi.json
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

# Rebuild only the ledger_core (Firefly) image
docker-build-ledger:
    docker-compose build ledger_core

# Rebuild only the vestry_brain image
docker-build-brain:
    docker-compose build vestry_brain

# View logs (all services)
docker-logs:
    docker-compose logs -f

# View logs for vestry_brain only
docker-logs-brain:
    docker-compose logs -f vestry_brain

# View logs for ledger_core only
docker-logs-ledger:
    docker-compose logs -f ledger_core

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
# Database Commands
# =====================================================

# Fix MariaDB external connection permissions
db-fix-permissions:
    chmod +x scripts/fix_mariadb_permissions.sh
    ./scripts/fix_mariadb_permissions.sh

# Connect to MariaDB CLI
db-cli:
    docker exec -it vestry-ledger-db mysql -u firefly -p12b9c92323d1b6deb79c2c723309c70e firefly

# Reset database (WARNING: destroys all data)
db-reset:
    docker-compose down -v
    docker-compose up -d ledger_db
    @echo "⏳ Waiting for database to initialize..."
    sleep 10
    docker-compose up -d

start:
    ./start.sh all
