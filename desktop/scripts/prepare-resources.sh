#!/usr/bin/env bash
# Assemble desktop/resources/{backend,python,frontend,pg,.dylibs} for electron-builder.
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

PBS_TAG="20260718"
PBS_PYTHON="3.12.13"
UNAME_S="$(uname -s)"
UNAME_M="$(uname -m)"
if [ "$UNAME_S" != "Darwin" ]; then
  echo "unsupported host OS for python-build-standalone macOS assets: ${UNAME_S}" >&2
  exit 1
fi

case "$UNAME_M" in
  arm64)
    PBS_ARCH="aarch64"
    PBS_SHA256="62aeee6161d57303a71a138b75fd5cc6fb8c89c4b1d9c7f0a052d89fa0b6652b"
    ;;
  x86_64)
    PBS_ARCH="x86_64"
    PBS_SHA256="10b47148de86f9d87ba6e96a3db606ced90a206a3454d7d6d8fa68536a05d81f"
    ;;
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
# 1. Backend source tree (vestry/, alembic/, migrations, metadata)
# ---------------------------------------------------------------------------
echo "==> backend source"
rm -rf "$RESOURCES/backend"
mkdir -p "$RESOURCES/backend"
rsync -a \
  --exclude '.DS_Store' --exclude '__pycache__' --exclude '*.py[co]' \
  --exclude '.pytest_cache' \
  "$REPO_ROOT/vestry" "$RESOURCES/backend/"
rsync -a --exclude '.DS_Store' --exclude '__pycache__' --exclude '*.py[co]' \
  "$REPO_ROOT/alembic" "$RESOURCES/backend/"
mkdir -p "$RESOURCES/backend/supabase/migrations"
rsync -a --delete --exclude '.DS_Store' \
  "$REPO_ROOT/supabase/migrations/" "$RESOURCES/backend/supabase/migrations/"
cp "$REPO_ROOT/alembic.ini" "$RESOURCES/backend/"
cp "$REPO_ROOT/LICENSE" "$RESOURCES/backend/"
cp "$REPO_ROOT/THIRD_PARTY_NOTICES.md" "$RESOURCES/backend/"

# json-render runs its upstream composer in Node; the Electron runAsNode fuse
# remains disabled. Ship a fixed runtime and a bundle of the pinned npm sources.
echo "==> json-render composer"
NODE_VERSION="22.22.1"
case "$UNAME_M" in
  arm64)
    GENUI_NODE_ARCH="arm64"
    GENUI_NODE_SHA256="679ad4966339e4ef4900f57996714864e4211b898825bb840c3086c419fbcef2"
    ;;
  x86_64)
    GENUI_NODE_ARCH="x64"
    GENUI_NODE_SHA256="07b13722d558790fca20bb1ecf61bde24b7a4863111f7be77fc57251a407359a"
    ;;
esac
GENUI_NODE_ARCHIVE="node-v${NODE_VERSION}-darwin-${GENUI_NODE_ARCH}.tar.gz"
GENUI_NODE_TEMP="$(mktemp -d)"
trap 'rm -rf "$GENUI_NODE_TEMP"' EXIT
curl --proto '=https' --tlsv1.2 -fL \
  "https://nodejs.org/dist/v${NODE_VERSION}/${GENUI_NODE_ARCHIVE}" \
  -o "$GENUI_NODE_TEMP/node.tar.gz"
printf '%s  %s\n' "$GENUI_NODE_SHA256" "$GENUI_NODE_TEMP/node.tar.gz" | shasum -a 256 --check
tar -xzf "$GENUI_NODE_TEMP/node.tar.gz" -C "$GENUI_NODE_TEMP"
mkdir -p "$RESOURCES/node/bin"
cp "$GENUI_NODE_TEMP/node-v${NODE_VERSION}-darwin-${GENUI_NODE_ARCH}/bin/node" "$RESOURCES/node/bin/node"
cp "$GENUI_NODE_TEMP/node-v${NODE_VERSION}-darwin-${GENUI_NODE_ARCH}/LICENSE" "$RESOURCES/node/LICENSE"
"$REPO_ROOT/frontend/node_modules/.bin/esbuild" \
  "$REPO_ROOT/frontend/scripts/genui-worker.mjs" --bundle --platform=node --format=cjs \
  --target=node22 --outfile="$RESOURCES/backend/vestry/genui/worker.cjs"
mkdir -p "$RESOURCES/node/licenses"
cp "$REPO_ROOT/frontend/node_modules/@json-render/core/LICENSE" "$RESOURCES/node/licenses/json-render-core.txt"
cp "$REPO_ROOT/frontend/node_modules/@json-render/react/LICENSE" "$RESOURCES/node/licenses/json-render-react.txt"
cp "$REPO_ROOT/frontend/node_modules/zod/LICENSE" "$RESOURCES/node/licenses/zod.txt"
rm -rf "$GENUI_NODE_TEMP"
trap - EXIT

# ---------------------------------------------------------------------------
# 2. Relocatable CPython + dependencies (python-build-standalone)
# ---------------------------------------------------------------------------
if [ "$SKIP_PYTHON" = false ]; then
  echo "==> python-build-standalone ${PBS_PYTHON} (${PBS_TRIPLE})"
  rm -rf "$RESOURCES/python"
  PYTHON_BUILD_TEMP="$(mktemp -d)"
  trap 'rm -rf "$PYTHON_BUILD_TEMP"' EXIT
  TMP_TGZ="$PYTHON_BUILD_TEMP/python.tar.gz"
  curl --proto '=https' --tlsv1.2 -fL "$PBS_URL" -o "$TMP_TGZ"
  printf '%s  %s\n' "$PBS_SHA256" "$TMP_TGZ" | shasum -a 256 --check
  mkdir -p "$RESOURCES/python-extract"
  tar -xzf "$TMP_TGZ" -C "$RESOURCES/python-extract"
  # Archive layout: python/{bin,lib,...} — flatten to resources/python.
  mv "$RESOURCES/python-extract/python" "$RESOURCES/python"
  rm -rf "$RESOURCES/python-extract"

  echo "==> installing locked backend dependencies into bundled python"
  DESKTOP_RUNTIME_LOCK="$DESKTOP_DIR/requirements-runtime.lock"
  DESKTOP_RUNTIME_BUILD_LOCK="$DESKTOP_DIR/requirements-runtime-build.lock"
  test -s "$DESKTOP_RUNTIME_LOCK" || {
    echo "desktop runtime lock is missing: $DESKTOP_RUNTIME_LOCK" >&2
    exit 1
  }
  test -s "$DESKTOP_RUNTIME_BUILD_LOCK" || {
    echo "desktop runtime build lock is missing: $DESKTOP_RUNTIME_BUILD_LOCK" >&2
    exit 1
  }
  # yfinance's pure-Python multitasking dependency publishes only an sdist.
  # Install its exact build backend from the canonical uv lock, then build the
  # hash-checked source without an isolated environment or unpinned downloads.
  "$RESOURCES/python/bin/python3" -m pip install \
    --disable-pip-version-check \
    --no-cache-dir \
    --require-hashes \
    --only-binary=:all: \
    --no-deps \
    -r "$DESKTOP_RUNTIME_BUILD_LOCK"
  "$RESOURCES/python/bin/python3" -m pip install \
    --disable-pip-version-check \
    --no-cache-dir \
    --require-hashes \
    --only-binary=:all: \
    --no-binary=multitasking \
    --no-build-isolation \
    --no-deps \
    -r "$DESKTOP_RUNTIME_LOCK"
  "$RESOURCES/python/bin/python3" -m pip uninstall --yes setuptools wheel
fi

# ---------------------------------------------------------------------------
# 3. PostgreSQL binaries (extracted from the pgembed wheel; pgvector bundled)
# ---------------------------------------------------------------------------
if [ "$SKIP_PYTHON" = false ]; then
  echo "==> postgres binaries from pgembed wheel"
  rm -rf "$RESOURCES/pg" "$RESOURCES/.dylibs"
  PG_PACKAGE_ROOT="$("$RESOURCES/python/bin/python3" -c 'import pgembed, pathlib; print(pathlib.Path(pgembed.__file__).resolve().parent)')"
  PG_ROOT="$PG_PACKAGE_ROOT/pginstall"
  PG_DYLIB_ROOT="$PG_PACKAGE_ROOT/.dylibs"
  case "$PG_PACKAGE_ROOT" in
    "$RESOURCES/python/"*) ;;
    *)
      echo "refusing to prune pgembed outside bundled Python: $PG_PACKAGE_ROOT" >&2
      exit 1
      ;;
  esac
  mkdir -p "$RESOURCES/pg" "$RESOURCES/.dylibs"
  rsync -a "$PG_ROOT/" "$RESOURCES/pg/"
  rsync -a "$PG_DYLIB_ROOT/" "$RESOURCES/.dylibs/"
  test -x "$RESOURCES/pg/bin/initdb" || { echo "initdb missing in $RESOURCES/pg/bin" >&2; exit 1; }
  test -f "$RESOURCES/.dylibs/libpq.5.dylib" || {
    echo "pgembed libpq missing in $RESOURCES/.dylibs" >&2
    exit 1
  }
  "$RESOURCES/pg/bin/initdb" --version
  echo "==> installing pg_trgm and pgcrypto into embedded PostgreSQL"
  bash "$SCRIPT_DIR/install-pg-contrib.sh" "$RESOURCES/pg/bin/pg_config" pg_trgm pgcrypto

  # Vestry's embedded databases use pgvector, pg_trgm, and pgcrypto. pgembed
  # also ships large search/analytics extensions plus PostgreSQL build headers
  # and static libraries. None are loaded by the application, but they add
  # ~125 MB to the notarization upload and extra native files to the signing
  # queue.
  echo "==> pruning unused PostgreSQL extensions and development files"
  find "$RESOURCES/pg/lib/postgresql" -maxdepth 1 -type f \
    \( -name 'pg_duckdb*.dylib' \
       -o -name 'pg_search*.dylib' \
       -o -name 'pg_textsearch*.dylib' \
       -o -name 'vectorscale*.dylib' \) \
    -delete
  find "$RESOURCES/pg/share/postgresql/extension" -maxdepth 1 -type f \
    \( -name 'pg_duckdb*' \
       -o -name 'pg_search*' \
       -o -name 'pg_textsearch*' \
       -o -name 'vectorscale*' \) \
    -delete
  rm -rf \
    "$RESOURCES/pg/include" \
    "$RESOURCES/pg/lib/pkgconfig" \
    "$RESOURCES/pg/lib/postgresql/pgxs"
  find "$RESOURCES/pg/lib" -maxdepth 1 -type f -name '*.a' -delete
  test -f "$RESOURCES/pg/lib/postgresql/vector.dylib" || {
    echo "pgvector missing after PostgreSQL resource pruning" >&2
    exit 1
  }
  test -f "$RESOURCES/pg/lib/postgresql/pg_trgm.dylib" || {
    echo "pg_trgm missing after PostgreSQL resource pruning" >&2
    exit 1
  }
  test -f "$RESOURCES/pg/lib/postgresql/pgcrypto.dylib" || {
    echo "pgcrypto missing after PostgreSQL resource pruning" >&2
    exit 1
  }
  test -f "$RESOURCES/pg/share/postgresql/extension/pgcrypto.control" || {
    echo "pgcrypto control file missing after PostgreSQL resource pruning" >&2
    exit 1
  }

  # The wheel is only the build-time source for the packaged PostgreSQL tree.
  # Keeping its embedded copy under site-packages would ship and individually
  # sign the same ~160 MB of native code twice.
  rm -rf "$PG_ROOT" "$PG_DYLIB_ROOT"

  # Wheels commonly ship their own test suites, notebook front-end assets,
  # headers, GUI toolkits and developer executables. The desktop sidecar is a
  # headless, pre-built runtime; none of these participate in Vestry features.
  # Keep this explicit and pair it with the import/engine smoke below rather
  # than deleting arbitrary metadata or type information.
  # OpenBB invokes the locked ruff executable while building its provider
  # extension registry on first use, so ruff must remain in the runtime.
  echo "==> pruning non-runtime Python assets"
  PYTHON_SITE_PACKAGES="$RESOURCES/python/lib/python3.12/site-packages"
  PYTHON_STDLIB="$RESOURCES/python/lib/python3.12"
  find "$PYTHON_SITE_PACKAGES" -type d \
    \( -name tests -o -name test \) -prune -print0 |
    while IFS= read -r -d '' test_tree; do
      rm -rf "$test_tree"
    done
  rm -rf \
    "$RESOURCES/python/share/jupyter" \
    "$RESOURCES/python/include" \
    "$RESOURCES/python/bin/idle3" \
    "$RESOURCES/python/bin/idle3.12" \
    "$PYTHON_STDLIB/idlelib" \
    "$PYTHON_STDLIB/tkinter" \
    "$RESOURCES/python/lib/tcl9" \
    "$RESOURCES/python/lib/tcl9.0" \
    "$RESOURCES/python/lib/tk9.0"
  find "$PYTHON_STDLIB/lib-dynload" -maxdepth 1 -type f \
    -name '_tkinter*.so' -delete
fi

# Both freshly installed and reused runtimes may contain bytecode generated by
# pip or local validation. Normalize either source before verification/signing.
echo "==> pruning generated Python bytecode"
bash "$SCRIPT_DIR/prune-runtime-bytecode.sh" "$RESOURCES/python"

# ---------------------------------------------------------------------------
# 4. Frontend build (local_app runtime mode)
# ---------------------------------------------------------------------------
if [ "$SKIP_FRONTEND" = false ]; then
  echo "==> frontend build (local_app mode)"
  rm -rf "$RESOURCES/frontend"
  (cd "$REPO_ROOT/frontend" && npm run build:desktop)
  rsync -a --exclude '.DS_Store' --exclude '*.map' \
    "$REPO_ROOT/frontend/dist/" "$RESOURCES/frontend/"
fi

echo "==> done. Local: cd desktop && npm run dist; release: npm run dist:sentry"
