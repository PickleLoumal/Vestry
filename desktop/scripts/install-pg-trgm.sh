#!/usr/bin/env bash
# Compatibility wrapper: build pg_trgm against the embedded PostgreSQL tree.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$SCRIPT_DIR/install-pg-contrib.sh" "${1:-}" pg_trgm
