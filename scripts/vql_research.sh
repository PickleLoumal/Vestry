#!/bin/bash
# Run headless VQL acceptance with all generated state on the research disk.
set -euo pipefail
cd "$(dirname "$0")/.."
source venv/bin/activate
VQL_ACCEPTANCE_STORAGE_ROOT="${VQL_ACCEPTANCE_STORAGE_ROOT:-/Volumes/Pickle Samsung SSD/.codex-artifacts/vql-runtime-20261016}"
export VQL_ACCEPTANCE_STORAGE_ROOT
export TMPDIR="$VQL_ACCEPTANCE_STORAGE_ROOT/tmp"
export PYTHONPYCACHEPREFIX="$VQL_ACCEPTANCE_STORAGE_ROOT/cache/pycache"
export XDG_CACHE_HOME="$VQL_ACCEPTANCE_STORAGE_ROOT/cache/xdg"
export PYTHONPATH="$VQL_ACCEPTANCE_STORAGE_ROOT/dependencies/vestry-vql-framework-20261015:$PWD"
export PYTEST_ADDOPTS="-o 'cache_dir=$VQL_ACCEPTANCE_STORAGE_ROOT/cache/pytest'"
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME" "$VQL_ACCEPTANCE_STORAGE_ROOT/logs"
log=$(mktemp "$VQL_ACCEPTANCE_STORAGE_ROOT/logs/command-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
python "$@" 2>&1 | tee "$log"
