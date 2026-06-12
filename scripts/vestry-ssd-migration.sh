#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SNAPSHOT_ROOT="${SNAPSHOT_ROOT:-${REPO_ROOT}/data-snapshots}"

LEDGER_CONTAINER="${LEDGER_CONTAINER:-vestry-ledger-db}"
RAG_CONTAINER="${RAG_CONTAINER:-vestry-pgvector}"

red() { printf '\033[31m%s\033[0m\n' "$*"; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
blue() { printf '\033[34m%s\033[0m\n' "$*"; }
yellow() { printf '\033[33m%s\033[0m\n' "$*"; }

require_running() {
  local container="$1"
  if ! docker inspect -f '{{.State.Running}}' "${container}" 2>/dev/null | grep -q '^true$'; then
    red "ERROR: ${container} is not running"
    red "Run: docker compose up -d ledger_db pgvector_db"
    exit 1
  fi
}

wait_db() {
  local container="$1" db="$2"
  local tries=0
  while ((tries < 90)); do
    if docker exec "${container}" pg_isready -U vestry -d "${db}" >/dev/null 2>&1; then
      return
    fi
    sleep 1
    ((tries++))
  done
  red "ERROR: ${container}/${db} did not become ready"
  exit 1
}

scalar() {
  docker exec "$1" psql -U vestry -d "$2" -Atc "$3" | tr -d '[:space:]'
}

table_count() {
  scalar "$1" "$2" "SELECT CASE WHEN to_regclass('public.$3') IS NULL THEN '0' ELSE (SELECT COUNT(*) FROM public.$3)::text END;"
}

public_table_count() {
  scalar "$1" "$2" "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE';"
}

write_counts() {
  local prefix="$1" out="$2"
  {
    printf '%s_LEDGER_TABLES=%s\n' "${prefix}" "$(public_table_count "${LEDGER_CONTAINER}" vestry_ledger)"
    printf '%s_LEDGERS=%s\n' "${prefix}" "$(table_count "${LEDGER_CONTAINER}" vestry_ledger ledgers)"
    printf '%s_ACCOUNTS=%s\n' "${prefix}" "$(table_count "${LEDGER_CONTAINER}" vestry_ledger accounts)"
    printf '%s_TRANSACTIONS=%s\n' "${prefix}" "$(table_count "${LEDGER_CONTAINER}" vestry_ledger transactions)"
    printf '%s_JOURNAL_ENTRIES=%s\n' "${prefix}" "$(table_count "${LEDGER_CONTAINER}" vestry_ledger journal_entries)"
    printf '%s_RAG_TABLES=%s\n' "${prefix}" "$(public_table_count "${RAG_CONTAINER}" vestry_rag)"
    printf '%s_RAG_CONVERSATIONS=%s\n' "${prefix}" "$(table_count "${RAG_CONTAINER}" vestry_rag rag_conversations)"
    printf '%s_CHAT_RUN_EVENTS=%s\n' "${prefix}" "$(table_count "${RAG_CONTAINER}" vestry_rag chat_run_events)"
    printf '%s_RAG_SESSION_META=%s\n' "${prefix}" "$(table_count "${RAG_CONTAINER}" vestry_rag rag_session_meta)"
    printf '%s_RAG_MEMORY_SHORT=%s\n' "${prefix}" "$(table_count "${RAG_CONTAINER}" vestry_rag rag_memory_short)"
    printf '%s_RAG_MEMORY_CURATED=%s\n' "${prefix}" "$(table_count "${RAG_CONTAINER}" vestry_rag rag_memory_curated)"
    printf '%s_RAG_USER_SKILL_PREFERENCES=%s\n' "${prefix}" "$(table_count "${RAG_CONTAINER}" vestry_rag rag_user_skill_preferences)"
  } > "${out}"
}

compare_counts() {
  local a="$1" ap="$2" b="$3" bp="$4"
  # shellcheck disable=SC1090
  source "${a}"
  # shellcheck disable=SC1090
  source "${b}"
  local keys=(LEDGER_TABLES LEDGERS ACCOUNTS TRANSACTIONS JOURNAL_ENTRIES RAG_TABLES RAG_CONVERSATIONS CHAT_RUN_EVENTS RAG_SESSION_META RAG_MEMORY_SHORT RAG_MEMORY_CURATED RAG_USER_SKILL_PREFERENCES)
  local key av bv failed=0
  for key in "${keys[@]}"; do
    av="${ap}_${key}"
    bv="${bp}_${key}"
    if [[ "${!av}" != "${!bv}" ]]; then
      red "count mismatch: ${key}: ${!av} != ${!bv}"
      failed=1
    fi
  done
  if [[ "${failed}" != 0 ]]; then
    exit 1
  fi
}

pack_existing() {
  local out="$1"
  shift
  local list
  list="$(mktemp)"
  for path in "$@"; do
    if [[ -e "${REPO_ROOT}/${path}" ]]; then
      printf '%s\n' "${path}" >> "${list}"
    fi
  done
  tar -C "${REPO_ROOT}" -czf "${out}" -T "${list}"
  rm -f "${list}"
}

update_latest() {
  local ts="$1"
  rm -f "${SNAPSHOT_ROOT}/latest.tmp"
  ln -s "${ts}" "${SNAPSHOT_ROOT}/latest.tmp"
  rm -f "${SNAPSHOT_ROOT}/latest"
  mv "${SNAPSHOT_ROOT}/latest.tmp" "${SNAPSHOT_ROOT}/latest"
}

backup() {
  require_running "${LEDGER_CONTAINER}"
  require_running "${RAG_CONTAINER}"
  command -v pg_restore >/dev/null
  command -v shasum >/dev/null

  local ts out before after
  ts="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
  out="${SNAPSHOT_ROOT}/${ts}"
  mkdir -p "${out}"

  blue "Creating Vestry SSD backup: ${out}"
  before="${out}/counts.before.env"
  after="${out}/counts.after.env"
  write_counts BEFORE "${before}"

  docker exec "${LEDGER_CONTAINER}" pg_dump -U vestry -d vestry_ledger -Fc --no-owner --no-acl > "${out}/vestry_ledger.dump"
  docker exec "${RAG_CONTAINER}" pg_dump -U vestry -d vestry_rag -Fc --no-owner --no-acl > "${out}/vestry_rag.dump"

  pg_restore -l "${out}/vestry_ledger.dump" >/dev/null
  pg_restore -l "${out}/vestry_rag.dump" >/dev/null

  pack_existing "${out}/vestry_env_files.tgz" config/.env.local config/.env .env frontend/.env.local
  pack_existing "${out}/vestry_local_data.tgz" data/user_uploads data/chroma_db

  write_counts AFTER "${after}"
  compare_counts "${before}" BEFORE "${after}" AFTER

  # shellcheck disable=SC1090
  source "${before}"
  cat > "${out}/MANIFEST.env" <<EOF
SNAPSHOT_AT_UTC=${ts}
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
RAG_MEMORY_CURATED=${BEFORE_RAG_MEMORY_CURATED}
RAG_USER_SKILL_PREFERENCES=${BEFORE_RAG_USER_SKILL_PREFERENCES}
EOF

  cat > "${out}/MANIFEST.txt" <<EOF
Vestry SSD backup ${ts}
ledger_tables=${BEFORE_LEDGER_TABLES}
ledgers=${BEFORE_LEDGERS}
accounts=${BEFORE_ACCOUNTS}
transactions=${BEFORE_TRANSACTIONS}
journal_entries=${BEFORE_JOURNAL_ENTRIES}
rag_tables=${BEFORE_RAG_TABLES}
rag_conversations=${BEFORE_RAG_CONVERSATIONS}
chat_run_events=${BEFORE_CHAT_RUN_EVENTS}
rag_session_meta=${BEFORE_RAG_SESSION_META}
rag_memory_short=${BEFORE_RAG_MEMORY_SHORT}
rag_memory_curated=${BEFORE_RAG_MEMORY_CURATED}
rag_user_skill_preferences=${BEFORE_RAG_USER_SKILL_PREFERENCES}
source_counts_unchanged=true
EOF

  (
    cd "${out}"
    shasum -a 256 vestry_ledger.dump vestry_rag.dump vestry_env_files.tgz vestry_local_data.tgz MANIFEST.env MANIFEST.txt > SHA256SUMS.txt
    chmod 600 vestry_ledger.dump vestry_rag.dump vestry_env_files.tgz vestry_local_data.tgz MANIFEST.env MANIFEST.txt SHA256SUMS.txt counts.before.env counts.after.env
  )
  update_latest "${ts}"

  green "Backup complete: ${out}"
  green "Verified: dumps readable and source counts unchanged"
  yellow "Next: docker compose stop, then eject the SSD"
}

resolve_snapshot() {
  local arg="${1:-}"
  if [[ -n "${arg}" && -d "${arg}" ]]; then
    cd "${arg}" && pwd -P
    return
  fi
  if [[ -n "${arg}" && -d "${SNAPSHOT_ROOT}/${arg}" ]]; then
    cd "${SNAPSHOT_ROOT}/${arg}" && pwd -P
    return
  fi
  if [[ -e "${SNAPSHOT_ROOT}/latest" ]]; then
    cd "${SNAPSHOT_ROOT}/latest" && pwd -P
    return
  fi
  red "ERROR: no snapshot found"
  exit 1
}

restore() {
  local snap actual expected
  snap="$(resolve_snapshot "${1:-}")"
  yellow "This will overwrite local DBs and env/data files from: ${snap}"
  if [[ "${FORCE:-0}" != "1" ]]; then
    read -r -p "Type 'overwrite' to continue: " answer
    [[ "${answer}" == "overwrite" ]] || exit 1
  fi
  (
    cd "${snap}"
    shasum -a 256 -c SHA256SUMS.txt
  )
  tar -xzf "${snap}/vestry_env_files.tgz" -C "${REPO_ROOT}"
  tar -xzf "${snap}/vestry_local_data.tgz" -C "${REPO_ROOT}"
  docker compose -f "${REPO_ROOT}/docker-compose.yml" up -d ledger_db pgvector_db
  wait_db "${LEDGER_CONTAINER}" vestry_ledger
  wait_db "${RAG_CONTAINER}" vestry_rag
  docker exec -i "${LEDGER_CONTAINER}" pg_restore -U vestry -d vestry_ledger --clean --if-exists --no-owner --no-acl < "${snap}/vestry_ledger.dump"
  docker exec -i "${RAG_CONTAINER}" pg_restore -U vestry -d vestry_rag --clean --if-exists --no-owner --no-acl < "${snap}/vestry_rag.dump"

  actual="${snap}/counts.restored.env"
  expected="${snap}/counts.expected.env"
  write_counts RESTORED "${actual}"
  # shellcheck disable=SC1090
  source "${snap}/MANIFEST.env"
  cat > "${expected}" <<EOF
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
EXPECTED_RAG_MEMORY_CURATED=${RAG_MEMORY_CURATED}
EXPECTED_RAG_USER_SKILL_PREFERENCES=${RAG_USER_SKILL_PREFERENCES}
EOF
  compare_counts "${expected}" EXPECTED "${actual}" RESTORED
  green "Restore complete and verified"
}

case "${1:-}" in
  backup) backup ;;
  restore) shift; restore "${1:-}" ;;
  *) red "Usage: $0 backup | restore [snapshot]"; exit 1 ;;
esac
