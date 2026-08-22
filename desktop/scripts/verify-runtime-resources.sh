#!/usr/bin/env bash
# Verify the assembled desktop runtime before any macOS signing or notarization.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"
REPO_ROOT="$(dirname "$DESKTOP_DIR")"
RESOURCES="${VESTRY_DESKTOP_RESOURCES:-$DESKTOP_DIR/resources}"
PG_BIN="$RESOURCES/pg/bin"
PYTHON="$RESOURCES/python/bin/python3"
export PYTHONDONTWRITEBYTECODE=1

required_postgres_tools=(
  initdb
  postgres
  pg_isready
  psql
  createdb
  pg_dump
  pg_restore
)
for tool in "${required_postgres_tools[@]}"; do
  test -x "$PG_BIN/$tool" || {
    echo "required PostgreSQL tool is missing or not executable: $PG_BIN/$tool" >&2
    exit 1
  }
  "$PG_BIN/$tool" --version >/dev/null
done

test -x "$PYTHON" || {
  echo "bundled Python is missing or not executable: $PYTHON" >&2
  exit 1
}
if find "$RESOURCES/python" -type f \( -name '*.pyc' -o -name '*.pyo' \) \
  -print -quit | grep -q .; then
  echo "generated Python bytecode remains in desktop runtime" >&2
  exit 1
fi
if find "$RESOURCES/python" -type d -name '__pycache__' -print -quit | grep -q .; then
  echo "Python bytecode cache directory remains in desktop runtime" >&2
  exit 1
fi
test -x "$RESOURCES/python/bin/ruff" || {
  echo "OpenBB runtime helper is missing or not executable: $RESOURCES/python/bin/ruff" >&2
  exit 1
}
"$RESOURCES/python/bin/ruff" --version >/dev/null
PYTHON_SITE_PACKAGES="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
PYTHON_STDLIB="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_paths()["stdlib"])')"
test -d "$RESOURCES/backend/vestry" || {
  echo "bundled Vestry backend is missing: $RESOURCES/backend/vestry" >&2
  exit 1
}
if ! diff -qr "$REPO_ROOT/supabase/migrations" "$RESOURCES/backend/supabase/migrations"; then
  echo "packaged backend migrations differ from the authoritative source tree" >&2
  exit 1
fi
test -f "$RESOURCES/.dylibs/libpq.5.dylib" || {
  echo "pgembed loader dependency is missing: $RESOURCES/.dylibs/libpq.5.dylib" >&2
  exit 1
}
test ! -d "$PYTHON_SITE_PACKAGES/pgembed/pginstall" || {
  echo "packaged PostgreSQL is duplicated inside site-packages/pgembed" >&2
  exit 1
}
test ! -d "$PYTHON_SITE_PACKAGES/pgembed/.dylibs" || {
  echo "packaged PostgreSQL loader libraries are duplicated inside pgembed" >&2
  exit 1
}
test ! -e "$RESOURCES/pg/lib/postgresql/pg_search.dylib" || {
  echo "unused pg_search extension was left in packaged PostgreSQL" >&2
  exit 1
}
test ! -e "$RESOURCES/pg/lib/postgresql/pg_duckdb.dylib" || {
  echo "unused pg_duckdb extension was left in packaged PostgreSQL" >&2
  exit 1
}
test -f "$RESOURCES/pg/lib/postgresql/vector.dylib" || {
  echo "required pgvector extension is missing" >&2
  exit 1
}
test -f "$RESOURCES/pg/lib/postgresql/pg_trgm.dylib" || {
  echo "required pg_trgm extension library is missing" >&2
  exit 1
}
test -f "$RESOURCES/pg/share/postgresql/extension/pg_trgm.control" || {
  echo "required pg_trgm extension control file is missing" >&2
  exit 1
}
test -f "$RESOURCES/pg/lib/postgresql/pgcrypto.dylib" || {
  echo "required pgcrypto extension library is missing" >&2
  exit 1
}
test -f "$RESOURCES/pg/share/postgresql/extension/pgcrypto.control" || {
  echo "required pgcrypto extension control file is missing" >&2
  exit 1
}
dev_only_packages=(
  polyfactory
  pytest
  pytest-asyncio
  mkdocs
  mkdocstrings
  mkdocstrings-python
  pydeps
  pyvis
)
for package in "${dev_only_packages[@]}"; do
  if "$PYTHON" -m pip show "$package" >/dev/null 2>&1; then
    echo "development-only package was included in desktop runtime: $package" >&2
    exit 1
  fi
done
"$PYTHON" -m pip check

if find "$PYTHON_SITE_PACKAGES" -type d \
  \( -name tests -o -name test \) -print -quit | grep -q .; then
  echo "third-party test tree remains in desktop runtime" >&2
  exit 1
fi
non_runtime_assets=(
  "$RESOURCES/python/share/jupyter"
  "$RESOURCES/python/include"
  "$RESOURCES/python/bin/idle3"
  "$RESOURCES/python/bin/idle3.12"
  "$PYTHON_STDLIB/idlelib"
  "$PYTHON_STDLIB/tkinter"
  "$RESOURCES/python/lib/tcl9"
  "$RESOURCES/python/lib/tcl9.0"
  "$RESOURCES/python/lib/tk9.0"
)
for asset in "${non_runtime_assets[@]}"; do
  if test -e "$asset"; then
    echo "non-runtime Python asset remains: $asset" >&2
    exit 1
  fi
done
if find "$PYTHON_STDLIB/lib-dynload" -maxdepth 1 -type f \
  -name '_tkinter*.so' -print -quit | grep -q .; then
  echo "non-runtime Python asset remains: _tkinter extension" >&2
  exit 1
fi

SMOKE_HOME="$(mktemp -d "${TMPDIR:-/tmp}/vestry-pg-resources.XXXXXX")"
cleanup() {
  if [[ -n "${PG_SMOKE_PID:-}" ]]; then
    kill "$PG_SMOKE_PID" 2>/dev/null || true
    wait "$PG_SMOKE_PID" 2>/dev/null || true
  fi
  rm -rf "$SMOKE_HOME"
}
trap cleanup EXIT

mkdir -p \
  "$SMOKE_HOME/cache/matplotlib" \
  "$SMOKE_HOME/cache/xdg" \
  "$SMOKE_HOME/cache/numba" \
  "$SMOKE_HOME/cache/joblib"
PYTHONPATH="$RESOURCES/backend" \
VESTRY_SCOUT_MEMORY_ROOT="$SMOKE_HOME/scout-memory" \
MPLCONFIGDIR="$SMOKE_HOME/cache/matplotlib" \
MPLBACKEND=Agg \
XDG_CACHE_HOME="$SMOKE_HOME/cache/xdg" \
NUMBA_CACHE_DIR="$SMOKE_HOME/cache/numba" \
JOBLIB_TEMP_FOLDER="$SMOKE_HOME/cache/joblib" \
"$PYTHON" - <<'PY'
import matplotlib

from vestry.agents.quant.agent import QuantAgent
from vestry.agents.scout.memory import ScoutMemory
from vestry.ledger.currencies import supported_currency_codes

if matplotlib.get_backend().lower() != "agg":
    raise RuntimeError(f"desktop matplotlib backend is not headless: {matplotlib.get_backend()}")
if "HKD" not in supported_currency_codes():
    raise RuntimeError("packaged backend currency catalog is unavailable")

agent = QuantAgent()
for engine_name in (
    "scoring_engine",
    "valuation_engine",
    "market_data_engine",
    "risk_model_engine",
    "cashflow_engine",
):
    if getattr(agent, engine_name) is None:
        raise RuntimeError(f"failed to initialize {engine_name}")

memory = ScoutMemory()
if memory.count() != 0:
    raise RuntimeError("fresh Scout memory is not empty")
PY

PYTHONPATH="$RESOURCES/backend" \
VESTRY_PG_BIN="$PG_BIN" \
VESTRY_PG_SMOKE_HOME="$SMOKE_HOME" \
"$PYTHON" - <<'PY'
import os
from pathlib import Path

from vestry.desktop.embedded_pg import EmbeddedPostgres

postgres = EmbeddedPostgres(Path(os.environ["VESTRY_PG_SMOKE_HOME"]))
try:
    runtime = postgres.ensure_running()
    postgres.ensure_database(runtime, "vestry_resource_smoke")
    if not postgres.ensure_extension(runtime, "vestry_resource_smoke", "vector"):
        raise RuntimeError("the packaged PostgreSQL runtime cannot load vector")
    if not postgres.ensure_extension(runtime, "vestry_resource_smoke", "pg_trgm"):
        raise RuntimeError("the packaged PostgreSQL runtime cannot load pg_trgm")
    if not postgres.ensure_extension(runtime, "vestry_resource_smoke", "pgcrypto"):
        raise RuntimeError("the packaged PostgreSQL runtime cannot load pgcrypto")
    similarity = postgres.execute_sql(
        runtime,
        "vestry_resource_smoke",
        "SELECT similarity('vestry', 'vestry')",
    )
    if "1" not in similarity:
        raise RuntimeError("the packaged pg_trgm similarity function is unavailable")
    digest = postgres.execute_sql(
        runtime,
        "vestry_resource_smoke",
        "SELECT encode(digest('vestry', 'sha256'), 'hex')",
    )
    if digest != "25a25f4373dd971bb919fe13707a09a5dd1ae3c12844f148a0af0affba50e451":
        raise RuntimeError("the packaged pgcrypto digest function is unavailable")
finally:
    postgres.stop()
PY
