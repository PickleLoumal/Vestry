#!/usr/bin/env bash
# Run electron-builder within explicit resource boundaries while it inspects
# the embedded Python and PostgreSQL trees during macOS code signing.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"
BUILDER="$DESKTOP_DIR/node_modules/.bin/electron-builder"
PRELOAD="$SCRIPT_DIR/limit-binary-file-inspections.cjs"

REQUESTED_LIMIT="${VESTRY_ELECTRON_BUILDER_NOFILE_LIMIT:-65536}"
MINIMUM_LIMIT=4096

if [[ ! "$REQUESTED_LIMIT" =~ ^[0-9]+$ ]] || (( REQUESTED_LIMIT < MINIMUM_LIMIT )); then
  echo "VESTRY_ELECTRON_BUILDER_NOFILE_LIMIT must be an integer >= ${MINIMUM_LIMIT}" >&2
  exit 1
fi

SOFT_LIMIT="$(ulimit -Sn)"
HARD_LIMIT="$(ulimit -Hn)"
TARGET_LIMIT="$REQUESTED_LIMIT"

if [[ "$HARD_LIMIT" != "unlimited" ]] && (( TARGET_LIMIT > HARD_LIMIT )); then
  TARGET_LIMIT="$HARD_LIMIT"
fi

if [[ "$SOFT_LIMIT" != "unlimited" ]] && (( SOFT_LIMIT < TARGET_LIMIT )); then
  ulimit -Sn "$TARGET_LIMIT"
fi

SOFT_LIMIT="$(ulimit -Sn)"
if [[ "$SOFT_LIMIT" != "unlimited" ]] && (( SOFT_LIMIT < MINIMUM_LIMIT )); then
  echo "electron-builder requires at least ${MINIMUM_LIMIT} open files; available soft limit is ${SOFT_LIMIT}" >&2
  exit 1
fi

test -x "$BUILDER" || {
  echo "electron-builder is not installed at $BUILDER; run npm ci in desktop first" >&2
  exit 1
}
test -f "$PRELOAD" || {
  echo "electron-builder binary inspection preload is missing at $PRELOAD" >&2
  exit 1
}

echo "electron-builder open-file limit: soft=${SOFT_LIMIT} hard=${HARD_LIMIT}"
cd "$DESKTOP_DIR"
exec node --require "$PRELOAD" "$BUILDER" --config electron-builder.yml "$@"
