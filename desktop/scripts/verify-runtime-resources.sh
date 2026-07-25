#!/usr/bin/env bash
# Verify the assembled desktop runtime before any macOS signing or notarization.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"
RESOURCES="${VESTRY_DESKTOP_RESOURCES:-$DESKTOP_DIR/resources}"
PG_BIN="$RESOURCES/pg/bin"
PYTHON="$RESOURCES/python/bin/python3"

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
test -d "$RESOURCES/backend/vestry" || {
  echo "bundled Vestry backend is missing: $RESOURCES/backend/vestry" >&2
  exit 1
}
test -f "$RESOURCES/.dylibs/libpq.5.dylib" || {
  echo "pgembed loader dependency is missing: $RESOURCES/.dylibs/libpq.5.dylib" >&2
  exit 1
}

SMOKE_HOME="$(mktemp -d "${TMPDIR:-/tmp}/vestry-pg-resources.XXXXXX")"
cleanup() {
  if [[ -n "${PG_SMOKE_PID:-}" ]]; then
    kill "$PG_SMOKE_PID" 2>/dev/null || true
    wait "$PG_SMOKE_PID" 2>/dev/null || true
  fi
  rm -rf "$SMOKE_HOME"
}
trap cleanup EXIT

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
finally:
    postgres.stop()
PY
