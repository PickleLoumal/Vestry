#!/usr/bin/env bash
# Assemble desktop/resources/{backend,python,frontend,pg} for electron-builder.
#
# Usage:
#   bash desktop/scripts/prepare-resources.sh [--skip-python] [--skip-frontend]
#
# Requires network for the python-build-standalone download and pip installs.
# Run from anywhere; paths are resolved relative to this script.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"
REPO_ROOT="$(dirname "$DESKTOP_DIR")"
RESOURCES="$DESKTOP_DIR/resources"

# Keep in sync with requirements.txt gaps documented in AGENTS.md.
EXTRA_PY_DEPS=(scipy numpy-financial mortgage riskfolio-lib cashflower chromadb pgembed)

PBS_TAG="${PBS_TAG:-20250409}"
PBS_PYTHON="${PBS_PYTHON:-3.12.10}"
UNAME_S="$(uname -s)"
UNAME_M="$(uname -m)"
if [ "$UNAME_S" != "Darwin" ]; then
  echo "unsupported host OS for python-build-standalone macOS assets: ${UNAME_S}" >&2
  exit 1
fi

case "$UNAME_M" in
  arm64) PBS_ARCH="aarch64" ;;
  x86_64) PBS_ARCH="x86_64" ;;
  *)
    echo "unsupported macOS architecture for python-build-standalone: ${UNAME_M}" >&2
    exit 1
    ;;
esac
PBS_TRIPLE="${PBS_ARCH}-apple-darwin"
PBS_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/cpython-${PBS_PYTHON}+${PBS_TAG}-${PBS_TRIPLE}-install_only.tar.gz"

SKIP_PYTHON=false
SKIP_FRONTEND=false
for arg in "$@"; do
  case "$arg" in
    --skip-python) SKIP_PYTHON=true ;;
    --skip-frontend) SKIP_FRONTEND=true ;;
    *) echo "unknown arg: $arg" >&2; exit 2 ;;
  esac
done

mkdir -p "$RESOURCES"

# ---------------------------------------------------------------------------
# 1. Backend source tree (vestry/, alembic/, metadata)
# ---------------------------------------------------------------------------
echo "==> backend source"
rm -rf "$RESOURCES/backend"
mkdir -p "$RESOURCES/backend"
rsync -a \
  --exclude '__pycache__' --exclude '*.pyc' --exclude '.pytest_cache' \
  "$REPO_ROOT/vestry" "$RESOURCES/backend/"
rsync -a --exclude '__pycache__' "$REPO_ROOT/alembic" "$RESOURCES/backend/"
cp "$REPO_ROOT/alembic.ini" "$RESOURCES/backend/"
cp "$REPO_ROOT/LICENSE" "$RESOURCES/backend/" 2>/dev/null || true
cp "$REPO_ROOT/THIRD_PARTY_NOTICES.md" "$RESOURCES/backend/" 2>/dev/null || true

# ---------------------------------------------------------------------------
# 2. Relocatable CPython + dependencies (python-build-standalone)
# ---------------------------------------------------------------------------
if [ "$SKIP_PYTHON" = false ]; then
  echo "==> python-build-standalone ${PBS_PYTHON} (${PBS_TRIPLE})"
  rm -rf "$RESOURCES/python"
  TMP_TGZ="$(mktemp -d)/python.tar.gz"
  curl -fL "$PBS_URL" -o "$TMP_TGZ"
  mkdir -p "$RESOURCES/python-extract"
  tar -xzf "$TMP_TGZ" -C "$RESOURCES/python-extract"
  # Archive layout: python/{bin,lib,...} — flatten to resources/python.
  mv "$RESOURCES/python-extract/python" "$RESOURCES/python"
  rm -rf "$RESOURCES/python-extract"

  echo "==> installing backend dependencies into bundled python"
  "$RESOURCES/python/bin/python3" -m pip install --upgrade pip
  "$RESOURCES/python/bin/python3" -m pip install -r "$REPO_ROOT/requirements.txt"
  "$RESOURCES/python/bin/python3" -m pip install "${EXTRA_PY_DEPS[@]}"
fi

# ---------------------------------------------------------------------------
# 3. PostgreSQL binaries (extracted from the pgembed wheel; pgvector bundled)
# ---------------------------------------------------------------------------
if [ "$SKIP_PYTHON" = false ]; then
  echo "==> postgres binaries from pgembed wheel"
  rm -rf "$RESOURCES/pg"
  PG_ROOT="$("$RESOURCES/python/bin/python3" -c 'import pgembed, pathlib; print(pathlib.Path(pgembed.__file__).resolve().parent / "pginstall")')"
  mkdir -p "$RESOURCES/pg"
  rsync -a "$PG_ROOT/" "$RESOURCES/pg/"
  test -x "$RESOURCES/pg/bin/initdb" || { echo "initdb missing in $RESOURCES/pg/bin" >&2; exit 1; }
fi

# ---------------------------------------------------------------------------
# 4. Frontend build (local_app runtime mode)
# ---------------------------------------------------------------------------
if [ "$SKIP_FRONTEND" = false ]; then
  echo "==> frontend build (local_app mode)"
  rm -rf "$RESOURCES/frontend"
  (cd "$REPO_ROOT/frontend" && npm run build:desktop)
  rsync -a --exclude '*.map' "$REPO_ROOT/frontend/dist/" "$RESOURCES/frontend/"
fi

echo "==> done. Local: cd desktop && npm run dist; release: npm run dist:sentry"
