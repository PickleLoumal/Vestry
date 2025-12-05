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
