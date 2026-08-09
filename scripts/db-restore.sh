#!/usr/bin/env bash
# Restore Vestry PostgreSQL data from data-snapshots/<ts>/ into running containers.
#
# Usage:
#   scripts/db-restore.sh                     # restores from data-snapshots/latest/
#   scripts/db-restore.sh <snapshot_dir>      # restores from a specific snapshot
#   FORCE=1 scripts/db-restore.sh             # skip the destructive-overwrite prompt
#
# Behavior:
#   - Waits up to 60s for both containers to become healthy / accepting connections.
#   - If either DB already contains user data, prompts for confirmation before
#     pg_restore --clean --if-exists (which DROPs all tables in the target DB).
#   - pgvector extension is preserved automatically (-Fc dump includes CREATE EXTENSION).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SNAPSHOT_ROOT="${REPO_ROOT}/data-snapshots"

LEDGER_CONTAINER="${LEDGER_CONTAINER:-vestry-ledger-db}"
LEDGER_DB="${LEDGER_DB:-vestry_ledger}"
LEDGER_USER="${LEDGER_USER:-vestry}"

RAG_CONTAINER="${RAG_CONTAINER:-vestry-pgvector}"
RAG_DB="${RAG_DB:-vestry_rag}"
RAG_USER="${RAG_USER:-vestry}"

red()   { printf '\033[31m%s\033[0m\n' "$*"; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
blue()  { printf '\033[34m%s\033[0m\n' "$*"; }
yellow(){ printf '\033[33m%s\033[0m\n' "$*"; }

resolve_snapshot() {
  local arg="${1:-}"
  if [[ -n "${arg}" ]]; then
    if [[ -d "${arg}" ]]; then
      echo "${arg}"
      return
    fi
    if [[ -d "${SNAPSHOT_ROOT}/${arg}" ]]; then
      echo "${SNAPSHOT_ROOT}/${arg}"
      return
    fi
    red "ERROR: snapshot '${arg}' not found"
    exit 1
  fi
  if [[ ! -L "${SNAPSHOT_ROOT}/latest" ]] && [[ ! -d "${SNAPSHOT_ROOT}/latest" ]]; then
    red "ERROR: no snapshot found at ${SNAPSHOT_ROOT}/latest"
    red "       run 'just db-snapshot' first, or pass an explicit snapshot dir."
    exit 1
  fi
  echo "${SNAPSHOT_ROOT}/latest"
}

wait_for_db() {
  # wait_for_db <container> <user> <db>
  local container="$1" user="$2" db="$3" tries=0
  blue "  waiting for ${container} (${db}) ..."
  while (( tries < 60 )); do
    if docker exec "${container}" pg_isready -U "${user}" -d "${db}" >/dev/null 2>&1; then
      green "    ready"
      return 0
    fi
    sleep 1
    ((tries++))
  done
  red "ERROR: ${container} did not become ready within 60s"
  exit 1
}

table_count() {
  # Returns number of user tables in public schema.
  docker exec "$1" psql -U "$2" -d "$3" -tAc \
    "SELECT COUNT(*) FROM information_schema.tables
     WHERE table_schema = 'public' AND table_type = 'BASE TABLE';" \
    2>/dev/null | tr -d ' \n' || echo "0"
}

confirm_overwrite() {
  # confirm_overwrite <container> <user> <db>
  local container="$1" user="$2" db="$3"
  local count
  count=$(table_count "${container}" "${user}" "${db}")
  if [[ "${count}" -gt 0 ]]; then
    yellow "  ${db} already has ${count} tables. pg_restore --clean will DROP them."
    if [[ "${FORCE:-0}" != "1" ]]; then
      read -r -p "  type 'yes' to overwrite ${db}: " ans
      if [[ "${ans}" != "yes" ]]; then
        red "  aborted"
        exit 1
      fi
    else
      yellow "  FORCE=1 set, proceeding without prompt"
    fi
  fi
}

restore_db() {
  # restore_db <container> <user> <db> <dump_file>
  local container="$1" user="$2" db="$3" dump_file="$4"
  if [[ ! -f "${dump_file}" ]]; then
    red "ERROR: dump file not found: ${dump_file}"
    exit 1
  fi
  blue "  restoring ${db} <- $(basename "${dump_file}") ($(wc -c < "${dump_file}" | tr -d ' ') bytes)"
  # --clean --if-exists: drops existing objects before recreating (idempotent on empty DB too).
  # --no-owner / --no-privileges: avoids errors if the new DB's role grants differ.
  # -i keeps stdin open so we can stream the dump file in.
  docker exec -i "${container}" pg_restore \
    -U "${user}" -d "${db}" \
    --clean --if-exists --no-owner --no-privileges \
    < "${dump_file}"
  green "    ok"
}

main() {
  local snapshot_dir
  snapshot_dir=$(resolve_snapshot "${1:-}")
  local resolved
  resolved=$(cd "${snapshot_dir}" && pwd -P)

  blue "Vestry DB restore from: ${resolved}"
  if [[ -f "${snapshot_dir}/manifest.json" ]]; then
    cat "${snapshot_dir}/manifest.json"
    echo
  fi

  wait_for_db "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}"
  wait_for_db "${RAG_CONTAINER}"    "${RAG_USER}"    "${RAG_DB}"

  confirm_overwrite "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}"
  confirm_overwrite "${RAG_CONTAINER}"    "${RAG_USER}"    "${RAG_DB}"

  restore_db "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "${snapshot_dir}/ledger.dump"
  restore_db "${RAG_CONTAINER}"    "${RAG_USER}"    "${RAG_DB}"    "${snapshot_dir}/rag.dump"

  green ""
  green "Restore complete."
  blue "  ledger accounts: $(docker exec "${LEDGER_CONTAINER}" psql -U "${LEDGER_USER}" -d "${LEDGER_DB}" -tAc 'SELECT COUNT(*) FROM accounts WHERE is_system=false;')"
  blue "  ledger txns:     $(docker exec "${LEDGER_CONTAINER}" psql -U "${LEDGER_USER}" -d "${LEDGER_DB}" -tAc 'SELECT COUNT(*) FROM current_transactions;')"
  blue "  rag users:       $(docker exec "${RAG_CONTAINER}" psql -U "${RAG_USER}" -d "${RAG_DB}" -tAc 'SELECT COUNT(*) FROM app_users;')"
}

main "$@"
