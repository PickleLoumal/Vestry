#!/usr/bin/env bash
# Vestry external-SSD migration helper.
#
# Commands:
#   backup   Create a complete migration snapshot on the SSD and prove source DB counts did not change.
#   restore  Restore/overwrite the local machine from the latest snapshot and verify counts.
#
# Snapshot contents:
#   data-snapshots/<timestamp>/
#     vestry_ledger.dump
#     vestry_rag.dump
#     vestry_env_files.tgz
#     vestry_local_data.tgz
#     MANIFEST.env
#     MANIFEST.txt
#     SHA256SUMS.txt

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SNAPSHOT_ROOT="${SNAPSHOT_ROOT:-${REPO_ROOT}/data-snapshots}"

LEDGER_CONTAINER="${LEDGER_CONTAINER:-vestry-ledger-db}"
LEDGER_DB="${LEDGER_DB:-vestry_ledger}"
LEDGER_USER="${LEDGER_USER:-vestry}"

RAG_CONTAINER="${RAG_CONTAINER:-vestry-pgvector}"
RAG_DB="${RAG_DB:-vestry_rag}"
RAG_USER="${RAG_USER:-vestry}"

red() { printf '\033[31m%s\033[0m\n' "$*"; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
blue() { printf '\033[34m%s\033[0m\n' "$*"; }
yellow() { printf '\033[33m%s\033[0m\n' "$*"; }

usage() {
  cat <<'EOF'
Usage:
  scripts/vestry-ssd-migration.sh backup
  scripts/vestry-ssd-migration.sh restore [snapshot_dir_or_name]

Environment:
  SNAPSHOT_ROOT=/path/to/data-snapshots   Override snapshot root.
  FORCE=1                                Restore without overwrite prompt.

Just aliases:
  just ssd-backup
  just ssd-restore
EOF
}

require_command() {
  if ! command -v "$1" >/dev/null 2>&1; then
    red "ERROR: required command not found: $1"
    exit 1
  fi
}

require_container_running() {
  local name="$1"
  if ! docker inspect -f '{{.State.Running}}' "${name}" 2>/dev/null | grep -q '^true$'; then
    red "ERROR: container '${name}' is not running."
    red "Run: docker compose up -d ledger_db pgvector_db"
    exit 1
  fi
}

wait_for_db() {
  local container="$1" user="$2" db="$3" tries=0
  blue "waiting for ${container} (${db}) ..."
  while ((tries < 90)); do
    if docker exec "${container}" pg_isready -U "${user}" -d "${db}" >/dev/null 2>&1; then
      green "  ready"
      return
    fi
    sleep 1
    ((tries++))
  done
  red "ERROR: ${container} did not become ready within 90s"
  exit 1
}

sql_scalar() {
  local container="$1" user="$2" db="$3" sql="$4"
  docker exec "${container}" psql -U "${user}" -d "${db}" -Atc "${sql}" | tr -d '[:space:]'
}

count_table() {
  local container="$1" user="$2" db="$3" table="$4"
  sql_scalar "${container}" "${user}" "${db}" \
    "SELECT CASE WHEN to_regclass('public.${table}') IS NULL THEN '0' ELSE (SELECT COUNT(*) FROM public.${table})::text END;"
}

count_public_tables() {
  local container="$1" user="$2" db="$3"
  sql_scalar "${container}" "${user}" "${db}" \
    "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE';"
}

collect_counts_prefix() {
  local prefix="$1"

  printf '%s_LEDGER_TABLES=%s\n' "${prefix}" "$(count_public_tables "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}")"
  printf '%s_LEDGERS=%s\n' "${prefix}" "$(count_table "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "ledgers")"
  printf '%s_ACCOUNTS=%s\n' "${prefix}" "$(count_table "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "accounts")"
  printf '%s_TRANSACTIONS=%s\n' "${prefix}" "$(count_table "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "transactions")"
  printf '%s_JOURNAL_ENTRIES=%s\n' "${prefix}" "$(count_table "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "journal_entries")"

  printf '%s_RAG_TABLES=%s\n' "${prefix}" "$(count_public_tables "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}")"
  printf '%s_RAG_CONVERSATIONS=%s\n' "${prefix}" "$(count_table "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "rag_conversations")"
  printf '%s_CHAT_RUN_EVENTS=%s\n' "${prefix}" "$(count_table "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "chat_run_events")"
  printf '%s_RAG_SESSION_META=%s\n' "${prefix}" "$(count_table "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "rag_session_meta")"
  printf '%s_RAG_MEMORY_SHORT=%s\n' "${prefix}" "$(count_table "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "rag_memory_short")"
  printf '%s_RAG_MEMORY_LONG=%s\n' "${prefix}" "$(count_table "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "rag_memory_long")"
  printf '%s_RAG_MEMORY_ENTITY=%s\n' "${prefix}" "$(count_table "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "rag_memory_entity")"
  printf '%s_RAG_MEMORY_CURATED=%s\n' "${prefix}" "$(count_table "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "rag_memory_curated")"
  printf '%s_RAG_USER_SKILL_PREFERENCES=%s\n' "${prefix}" "$(count_table "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "rag_user_skill_preferences")"
}

write_tar_if_any() {
  local out_file="$1"
  shift

  local list_file
  list_file="$(mktemp)"
  for path in "$@"; do
    if [[ -e "${REPO_ROOT}/${path}" ]]; then
      printf '%s\n' "${path}" >> "${list_file}"
    fi
  done

  if [[ -s "${list_file}" ]]; then
    tar -C "${REPO_ROOT}" -czf "${out_file}" -T "${list_file}"
  else
    tar -czf "${out_file}" --files-from /dev/null
  fi
  rm -f "${list_file}"
}

validate_dump() {
  local dump_file="$1"
  local min_bytes="$2"
  local size
  size="$(wc -c < "${dump_file}" | tr -d ' ')"
  if [[ "${size}" -lt "${min_bytes}" ]]; then
    red "ERROR: ${dump_file} is suspiciously small (${size} bytes)."
    exit 1
  fi
  pg_restore -l "${dump_file}" >/dev/null
}

compare_counts() {
  local left_file="$1" left_prefix="$2" right_file="$3" right_prefix="$4"
  local keys=(
    LEDGER_TABLES LEDGERS ACCOUNTS TRANSACTIONS JOURNAL_ENTRIES
    RAG_TABLES RAG_CONVERSATIONS CHAT_RUN_EVENTS RAG_SESSION_META
    RAG_MEMORY_SHORT RAG_MEMORY_LONG RAG_MEMORY_ENTITY RAG_MEMORY_CURATED
    RAG_USER_SKILL_PREFERENCES
  )

  # shellcheck disable=SC1090
  source "${left_file}"
  # shellcheck disable=SC1090
  source "${right_file}"

  local key left_var right_var left_val right_val failed=0
  for key in "${keys[@]}"; do
    left_var="${left_prefix}_${key}"
    right_var="${right_prefix}_${key}"
    left_val="${!left_var:-}"
    right_val="${!right_var:-}"
    if [[ "${left_val}" != "${right_val}" ]]; then
      red "count mismatch: ${key}: ${left_val} != ${right_val}"
      failed=1
    fi
  done

  if [[ "${failed}" != "0" ]]; then
    exit 1
  fi
}

update_latest_symlink() {
  local ts="$1"
  rm -f "${SNAPSHOT_ROOT}/latest.tmp"
  ln -sfn "${ts}" "${SNAPSHOT_ROOT}/latest.tmp"
  rm -f "${SNAPSHOT_ROOT}/latest"
  mv -f "${SNAPSHOT_ROOT}/latest.tmp" "${SNAPSHOT_ROOT}/latest"
}

backup() {
  require_command docker
  require_command pg_restore
  require_command shasum
  require_container_running "${LEDGER_CONTAINER}"
  require_container_running "${RAG_CONTAINER}"

  local ts out_dir before_counts after_counts git_head
  ts="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
  out_dir="${SNAPSHOT_ROOT}/${ts}"
  before_counts="${out_dir}/counts.before.env"
  after_counts="${out_dir}/counts.after.env"

  blue "Vestry SSD backup: ${ts}"
  mkdir -p "${out_dir}"

  collect_counts_prefix "BEFORE" > "${before_counts}"

  blue "dumping ${LEDGER_DB} -> vestry_ledger.dump"
  docker exec "${LEDGER_CONTAINER}" pg_dump -U "${LEDGER_USER}" -d "${LEDGER_DB}" -Fc --no-owner --no-acl > "${out_dir}/vestry_ledger.dump"

  blue "dumping ${RAG_DB} -> vestry_rag.dump"
  docker exec "${RAG_CONTAINER}" pg_dump -U "${RAG_USER}" -d "${RAG_DB}" -Fc --no-owner --no-acl > "${out_dir}/vestry_rag.dump"

  blue "packing env files"
  write_tar_if_any "${out_dir}/vestry_env_files.tgz" \
    "config/.env.local" \
    "config/.env" \
    ".env" \
    "frontend/.env.local"

  blue "packing local data files"
  write_tar_if_any "${out_dir}/vestry_local_data.tgz" \
    "data/user_uploads" \
    "data/chroma_db"

  blue "validating dump readability"
  validate_dump "${out_dir}/vestry_ledger.dump" 1024
  validate_dump "${out_dir}/vestry_rag.dump" 1024

  collect_counts_prefix "AFTER" > "${after_counts}"
  compare_counts "${before_counts}" "BEFORE" "${after_counts}" "AFTER"

  git_head="$(git -C "${REPO_ROOT}" rev-parse HEAD 2>/dev/null || printf 'unknown')"

  # shellcheck disable=SC1090
  source "${before_counts}"
  cat > "${out_dir}/MANIFEST.env" <<EOF
SNAPSHOT_AT_UTC=${ts}
GIT_HEAD=${git_head}
LEDGER_TABLES=${BEFORE_LEDGER_TABLES}
LEDGERS=${BEFORE_LEDGERS}
ACCOUNTS=${BEFORE_ACCOUNTS}
TRANSACTIONS=${BEFORE_TRANSACTIONS}
JOURNAL_ENTRIES=${BEFORE_JOURNAL_ENTRIES}
RAG_TABLES=${BEFORE_RAG_TABLES}
RAG_CONVERSATIONS=${BEFORE_RAG_CONVERSATIONS}
CHAT_RUN_EVENTS=${BEFORE_CHAT_RUN_EVENTS}
RAG_SESSION_META=${BEFORE_RAG_SESSION_META}
RAG_MEMORY_SHORT=${BEFORE_RAG_MEMORY_SHORT}
RAG_MEMORY_LONG=${BEFORE_RAG_MEMORY_LONG}
RAG_MEMORY_ENTITY=${BEFORE_RAG_MEMORY_ENTITY}
RAG_MEMORY_CURATED=${BEFORE_RAG_MEMORY_CURATED}
RAG_USER_SKILL_PREFERENCES=${BEFORE_RAG_USER_SKILL_PREFERENCES}
EOF

  cat > "${out_dir}/MANIFEST.txt" <<EOF
Vestry SSD migration snapshot
Created UTC: ${ts}
Repo: ${REPO_ROOT}
Git HEAD: ${git_head}

Ledger counts:
- tables: ${BEFORE_LEDGER_TABLES}
- ledgers: ${BEFORE_LEDGERS}
- accounts: ${BEFORE_ACCOUNTS}
- transactions: ${BEFORE_TRANSACTIONS}
- journal_entries: ${BEFORE_JOURNAL_ENTRIES}

RAG/session/memory counts:
- tables: ${BEFORE_RAG_TABLES}
- rag_conversations: ${BEFORE_RAG_CONVERSATIONS}
- chat_run_events: ${BEFORE_CHAT_RUN_EVENTS}
- rag_session_meta: ${BEFORE_RAG_SESSION_META}
- rag_memory_short: ${BEFORE_RAG_MEMORY_SHORT}
- rag_memory_long: ${BEFORE_RAG_MEMORY_LONG}
- rag_memory_entity: ${BEFORE_RAG_MEMORY_ENTITY}
- rag_memory_curated: ${BEFORE_RAG_MEMORY_CURATED}
- rag_user_skill_preferences: ${BEFORE_RAG_USER_SKILL_PREFERENCES}

Backup integrity:
- pg_restore -l succeeded for both dumps.
- Source counts before and after backup matched exactly.
EOF

  (
    cd "${out_dir}"
    shasum -a 256 vestry_ledger.dump vestry_rag.dump vestry_env_files.tgz vestry_local_data.tgz MANIFEST.env MANIFEST.txt > SHA256SUMS.txt
    chmod 600 vestry_ledger.dump vestry_rag.dump vestry_env_files.tgz vestry_local_data.tgz MANIFEST.env MANIFEST.txt SHA256SUMS.txt counts.before.env counts.after.env
  )

  update_latest_symlink "${ts}"

  green "backup complete: ${out_dir}"
  green "source verification passed: row counts unchanged after backup"
  yellow "Before unplugging the SSD, stop local services: docker compose down"
}

resolve_snapshot() {
  local arg="${1:-}"
  if [[ -n "${arg}" ]]; then
    if [[ -d "${arg}" ]]; then
      (cd "${arg}" && pwd -P)
      return
    fi
    if [[ -d "${SNAPSHOT_ROOT}/${arg}" ]]; then
      (cd "${SNAPSHOT_ROOT}/${arg}" && pwd -P)
      return
    fi
    red "ERROR: snapshot not found: ${arg}"
    exit 1
  fi

  if [[ ! -e "${SNAPSHOT_ROOT}/latest" ]]; then
    red "ERROR: no latest snapshot found at ${SNAPSHOT_ROOT}/latest"
    red "Run on the old machine first: just ssd-backup"
    exit 1
  fi
  (cd "${SNAPSHOT_ROOT}/latest" && pwd -P)
}

confirm_restore() {
  if [[ "${FORCE:-0}" == "1" ]]; then
    yellow "FORCE=1 set; restore will overwrite without prompt."
    return
  fi
  yellow "This will overwrite local Vestry DBs and local env/data files on this machine."
  read -r -p "Type 'overwrite' to continue: " answer
  if [[ "${answer}" != "overwrite" ]]; then
    red "aborted"
    exit 1
  fi
}

restore_db() {
  local container="$1" user="$2" db="$3" dump_file="$4"
  blue "restoring ${db} from $(basename "${dump_file}")"
  docker exec -i "${container}" pg_restore \
    -U "${user}" \
    -d "${db}" \
    --clean \
    --if-exists \
    --no-owner \
    --no-acl \
    < "${dump_file}"
}

write_current_counts() {
  local prefix="$1" out_file="$2"
  collect_counts_prefix "${prefix}" > "${out_file}"
}

verify_restored_counts() {
  local snapshot_dir="$1" actual_counts="$2"
  local expected_counts="${snapshot_dir}/expected.env"

  # shellcheck disable=SC1090
  source "${snapshot_dir}/MANIFEST.env"
  cat > "${expected_counts}" <<EOF
EXPECTED_LEDGER_TABLES=${LEDGER_TABLES}
EXPECTED_LEDGERS=${LEDGERS}
EXPECTED_ACCOUNTS=${ACCOUNTS}
EXPECTED_TRANSACTIONS=${TRANSACTIONS}
EXPECTED_JOURNAL_ENTRIES=${JOURNAL_ENTRIES}
EXPECTED_RAG_TABLES=${RAG_TABLES}
EXPECTED_RAG_CONVERSATIONS=${RAG_CONVERSATIONS}
EXPECTED_CHAT_RUN_EVENTS=${CHAT_RUN_EVENTS}
EXPECTED_RAG_SESSION_META=${RAG_SESSION_META}
EXPECTED_RAG_MEMORY_SHORT=${RAG_MEMORY_SHORT}
EXPECTED_RAG_MEMORY_LONG=${RAG_MEMORY_LONG}
EXPECTED_RAG_MEMORY_ENTITY=${RAG_MEMORY_ENTITY}
EXPECTED_RAG_MEMORY_CURATED=${RAG_MEMORY_CURATED}
EXPECTED_RAG_USER_SKILL_PREFERENCES=${RAG_USER_SKILL_PREFERENCES}
EOF
  compare_counts "${expected_counts}" "EXPECTED" "${actual_counts}" "RESTORED"
}

restore() {
  require_command docker
  require_command pg_restore
  require_command shasum

  local snapshot_dir restored_counts
  snapshot_dir="$(resolve_snapshot "${1:-}")"
  restored_counts="${snapshot_dir}/counts.restored.env"

  if [[ ! -f "${snapshot_dir}/MANIFEST.env" ]]; then
    red "ERROR: snapshot is missing MANIFEST.env: ${snapshot_dir}"
    exit 1
  fi

  blue "Vestry SSD restore from: ${snapshot_dir}"
  (
    cd "${snapshot_dir}"
    shasum -a 256 -c SHA256SUMS.txt
  )

  validate_dump "${snapshot_dir}/vestry_ledger.dump" 1024
  validate_dump "${snapshot_dir}/vestry_rag.dump" 1024

  confirm_restore

  blue "syncing env files"
  tar -xzf "${snapshot_dir}/vestry_env_files.tgz" -C "${REPO_ROOT}"

  blue "syncing local data files"
  tar -xzf "${snapshot_dir}/vestry_local_data.tgz" -C "${REPO_ROOT}"

  blue "starting database containers"
  docker compose -f "${REPO_ROOT}/docker-compose.yml" up -d ledger_db pgvector_db
  wait_for_db "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}"
  wait_for_db "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}"

  restore_db "${LEDGER_CONTAINER}" "${LEDGER_USER}" "${LEDGER_DB}" "${snapshot_dir}/vestry_ledger.dump"
  restore_db "${RAG_CONTAINER}" "${RAG_USER}" "${RAG_DB}" "${snapshot_dir}/vestry_rag.dump"

  write_current_counts "RESTORED" "${restored_counts}"
  verify_restored_counts "${snapshot_dir}" "${restored_counts}"

  if [[ -x "${REPO_ROOT}/venv/bin/alembic" ]]; then
    blue "running alembic upgrade head"
    (cd "${REPO_ROOT}" && . venv/bin/activate && alembic upgrade head)
  else
    yellow "venv/bin/alembic not found; skipped alembic upgrade head"
  fi

  green "restore complete and verified"
  blue "snapshot: ${snapshot_dir}"
}

case "${1:-}" in
  backup)
    shift
    backup "$@"
    ;;
  restore)
    shift
    restore "$@"
    ;;
  -h|--help|help|"")
    usage
    ;;
  *)
    red "ERROR: unknown command: $1"
    usage
    exit 1
    ;;
esac
