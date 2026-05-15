#!/usr/bin/env bash
# Snapshot both Vestry PostgreSQL databases to data-snapshots/<timestamp>/.
#
# Produces:
#   data-snapshots/<UTC ISO>/
#     ledger.dump      (pg_dump -Fc of vestry_ledger)
#     rag.dump         (pg_dump -Fc of vestry_rag, includes pgvector extension)
#     manifest.json    (sizes, row counts, container image tags, git HEAD)
#   data-snapshots/latest -> <timestamp>   (symlink, atomically updated)
#
# Format: pg_dump custom (-Fc). Compressed, restorable with pg_restore,
# preserves owners / extensions / sequences / large objects.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SNAPSHOT_ROOT="${REPO_ROOT}/data-snapshots"
TS="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
OUT_DIR="${SNAPSHOT_ROOT}/${TS}"

LEDGER_CONTAINER="${LEDGER_CONTAINER:-vestry-ledger-db}"
LEDGER_DB="${LEDGER_DB:-vestry_ledger}"
LEDGER_USER="${LEDGER_USER:-vestry}"

RAG_CONTAINER="${RAG_CONTAINER:-vestry-pgvector}"
RAG_DB="${RAG_DB:-vestry_rag}"
RAG_USER="${RAG_USER:-vestry}"

red()   { printf '\033[31m%s\033[0m\n' "$*"; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
blue()  { printf '\033[34m%s\033[0m\n' "$*"; }

require_container() {
  local name="$1"
  if ! docker inspect -f '{{.State.Running}}' "${name}" 2>/dev/null | grep -q '^true$'; then
    red "ERROR: container '${name}' is not running."
    red "       start it first (e.g. 'docker compose up -d ${name#vestry-}_db' or 'just docker-start')"
    exit 1
  fi
}

dump_db() {
  # dump_db <container> <user> <db> <out_file>
  local container="$1" user="$2" db="$3" out_file="$4"
  blue "  dumping ${db} from ${container} -> $(basename "${out_file}")"
  # docker exec does not allocate a TTY by default, so binary stdout is safe.
  # pg_dump -Fc: custom format, restorable with pg_restore.
  docker exec "${container}" pg_dump -U "${user}" -Fc -d "${db}" > "${out_file}"
  local size
  size=$(wc -c < "${out_file}" | tr -d ' ')
  if [[ "${size}" -lt 1024 ]]; then
    red "ERROR: dump file ${out_file} is suspiciously small (${size} bytes)."
    exit 1
  fi
  green "    ok (${size} bytes)"
}

count_rows() {
  # count_rows <container> <user> <db> <table>
  docker exec "$1" psql -U "$2" -d "$3" -tAc "SELECT COUNT(*) FROM ${4};" 2>/dev/null || echo "0"
}

main() {
  blue "Vestry DB snapshot @ ${TS}"

  require_container "${LEDGER_CONTAINER}"
  require_container "${RAG_CONTAINER}"

  mkdir -p "${OUT_DIR}"

  dump_db "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "${OUT_DIR}/ledger.dump"
  dump_db "${RAG_CONTAINER}"    "${RAG_USER}"    "${RAG_DB}"    "${OUT_DIR}/rag.dump"

  blue "  collecting manifest"
  local ledger_image rag_image git_head
  ledger_image=$(docker inspect -f '{{.Config.Image}}' "${LEDGER_CONTAINER}")
  rag_image=$(docker inspect -f '{{.Config.Image}}' "${RAG_CONTAINER}")
  git_head=$(git -C "${REPO_ROOT}" rev-parse HEAD 2>/dev/null || echo "unknown")

  local accounts_count txn_count posting_count user_count
  accounts_count=$(count_rows "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "accounts WHERE is_system=false")
  txn_count=$(count_rows "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "transactions")
  posting_count=$(count_rows "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "postings")
  user_count=$(count_rows "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "app_users")

  cat > "${OUT_DIR}/manifest.json" <<EOF
{
  "snapshot_at_utc": "${TS}",
  "git_head": "${git_head}",
  "ledger": {
    "container": "${LEDGER_CONTAINER}",
    "image": "${ledger_image}",
    "database": "${LEDGER_DB}",
    "dump_file": "ledger.dump",
    "dump_bytes": $(wc -c < "${OUT_DIR}/ledger.dump" | tr -d ' '),
    "user_accounts": ${accounts_count},
    "transactions": ${txn_count},
    "postings": ${posting_count}
  },
  "rag": {
    "container": "${RAG_CONTAINER}",
    "image": "${rag_image}",
    "database": "${RAG_DB}",
    "dump_file": "rag.dump",
    "dump_bytes": $(wc -c < "${OUT_DIR}/rag.dump" | tr -d ' '),
    "app_users": ${user_count}
  }
}
EOF

  # Update 'latest' symlink atomically.
  ln -sfn "${TS}" "${SNAPSHOT_ROOT}/latest.tmp"
  mv -f "${SNAPSHOT_ROOT}/latest.tmp" "${SNAPSHOT_ROOT}/latest"

  green ""
  green "Snapshot complete: ${OUT_DIR}"
  green "  latest -> ${TS}"
  cat "${OUT_DIR}/manifest.json"
}

main "$@"
