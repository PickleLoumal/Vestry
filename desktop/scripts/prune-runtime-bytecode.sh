#!/usr/bin/env bash
# Remove generated Python bytecode from the packaged desktop runtime.

set -euo pipefail

PYTHON_ROOT="${1:?usage: prune-runtime-bytecode.sh <python-runtime-root>}"
test -d "$PYTHON_ROOT" || {
  echo "Python runtime root does not exist: $PYTHON_ROOT" >&2
  exit 1
}

find "$PYTHON_ROOT" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
find "$PYTHON_ROOT" -depth -type d -name '__pycache__' -empty -delete

if find "$PYTHON_ROOT" -type f \( -name '*.pyc' -o -name '*.pyo' \) \
  -print -quit | grep -q .; then
  echo "generated Python bytecode remains after pruning" >&2
  exit 1
fi

if find "$PYTHON_ROOT" -type d -name '__pycache__' -print -quit | grep -q .; then
  echo "Python bytecode cache directory remains after pruning" >&2
  exit 1
fi
