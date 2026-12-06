#!/usr/bin/env bash
# Smoke-test the packaged desktop runtime (sidecar + embedded PG + auth).
#
# The release workflow and local iteration run this same script so CI failures
# are reproducible without building/signing a DMG.
#
# Usage:
#   # Against an installed .app (what release CI does):
#   bash desktop/scripts/smoke-packaged.sh --app "/Applications/Vestry.app"
#
#   # Against the assembled resources tree (fast local loop, no DMG):
#   bash desktop/scripts/smoke-packaged.sh --resources desktop/resources
#
# Required environment:
#   SMOKE_EMAIL, SMOKE_PASSWORD          Supabase test-user credentials
#   SMOKE_SUPABASE_URL, SMOKE_SUPABASE_KEY  Supabase project URL + publishable key
# Optional:
#   SMOKE_PORT (default 38642), SMOKE_BUILD_ID (default dev-smoke),
#   SMOKE_READY_TIMEOUT_SECONDS (default 300, includes cold dependency loading),
#   SMOKE_KEEP_HOME=1 to preserve the temp data home for inspection.

set -euo pipefail

backend_root=""
pg_bin=""
python_bin=""
static_dir=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --app)
      app_root="$2/Contents"
      backend_root="$app_root/Resources/backend"
      pg_bin="$app_root/Resources/pg/bin"
      python_bin="$app_root/Resources/python/bin/python3"
      static_dir="$app_root/Resources/frontend"
      shift 2
      ;;
    --resources)
      resources="$2"
      backend_root="$resources/backend"
      pg_bin="$resources/pg/bin"
      python_bin="$resources/python/bin/python3"
      static_dir="$resources/frontend"
      shift 2
      ;;
    *)
      echo "unknown arg: $1" >&2
      exit 2
      ;;
  esac
done

[[ -n "$backend_root" ]] || { echo "pass --app <Vestry.app> or --resources <dir>" >&2; exit 2; }
for path in "$backend_root/vestry" "$backend_root/alembic.ini" "$backend_root/ledger-bootstrap.sql" "$pg_bin/initdb" "$python_bin"; do
  [[ -e "$path" ]] || { echo "missing packaged runtime piece: $path" >&2; exit 1; }
done
for var in SMOKE_EMAIL SMOKE_PASSWORD SMOKE_SUPABASE_URL SMOKE_SUPABASE_KEY; do
  [[ -n "${!var:-}" ]] || { echo "required env var is empty: $var" >&2; exit 2; }
done

smoke_port="${SMOKE_PORT:-38642}"
ready_timeout="${SMOKE_READY_TIMEOUT_SECONDS:-300}"
[[ "$ready_timeout" =~ ^[1-9][0-9]*$ ]] || {
  echo "SMOKE_READY_TIMEOUT_SECONDS must be a positive integer" >&2
  exit 2
}
build_id="${SMOKE_BUILD_ID:-dev-smoke}"
startup_token="release-smoke-token"
work_dir="$(mktemp -d "${TMPDIR:-/tmp}/vestry-smoke.XXXXXX")"
smoke_home="$work_dir/home"
smoke_log="$work_dir/sidecar.log"
cookie_jar="$work_dir/cookies"

env \
  PYTHONPATH="$backend_root" \
  PYTHONUNBUFFERED=1 \
  PYTHONPYCACHEPREFIX="$smoke_home/cache/pycache" \
  VESTRY_PG_BIN="$pg_bin" \
  VESTRY_DESKTOP_BUILD_ID="$build_id" \
  VESTRY_DESKTOP_STARTUP_TOKEN="$startup_token" \
  SUPABASE_URL="$SMOKE_SUPABASE_URL" \
  CORS_ALLOWED_ORIGINS="[\"http://127.0.0.1:${smoke_port}\"]" \
  "$python_bin" -P -m vestry.desktop.serve \
  --home "$smoke_home" \
  --port "$smoke_port" \
  --static "$static_dir" \
  >"$smoke_log" 2>&1 &
smoke_pid=$!

remove_work_dir() {
  for _ in {1..10}; do
    if rm -rf "$work_dir" 2>/dev/null; then
      return 0
    fi
    # Embedded PostgreSQL can finish flushing files just after the sidecar
    # parent exits. Retry the idempotent removal instead of turning an
    # otherwise successful smoke test into a cleanup race failure.
    sleep 1
  done
  echo "failed to remove smoke home after PostgreSQL shutdown: $work_dir" >&2
  return 1
}

cleanup() {
  local status=$?
  local cleanup_status=0
  if [[ $status -ne 0 ]]; then
    echo "--- sidecar log (last 200 lines) ---" >&2
    tail -n 200 "$smoke_log" >&2 || true
  fi
  kill "$smoke_pid" 2>/dev/null || true
  wait "$smoke_pid" 2>/dev/null || true
  if [[ "${SMOKE_KEEP_HOME:-0}" = "1" ]]; then
    echo "smoke home preserved at: $work_dir" >&2
  else
    remove_work_dir || cleanup_status=$?
  fi
  if [[ $status -eq 0 && $cleanup_status -ne 0 ]]; then
    status=$cleanup_status
  fi
  exit "$status"
}
trap cleanup EXIT

echo "==> waiting up to ${ready_timeout}s for /ready on :${smoke_port}"
ready=false
ready_started=$SECONDS
while (( SECONDS - ready_started < ready_timeout )); do
  if curl --fail --silent --connect-timeout 1 --max-time 2 \
    "http://127.0.0.1:${smoke_port}/ready" >/dev/null; then
    ready=true
    break
  fi
  if ! kill -0 "$smoke_pid" 2>/dev/null; then
    echo "sidecar exited before becoming healthy" >&2
    break
  fi
  sleep 1
done
if [[ "$ready" != "true" ]]; then
  echo "Sidecar did not become ready after $((SECONDS - ready_started))s (budget ${ready_timeout}s)." >&2
  exit 1
fi
grep '^VESTRY_DESKTOP_STAGE ' "$smoke_log"
grep -q '^VESTRY_DESKTOP_STAGE stage=ledger_initialized ' "$smoke_log" || {
  echo "Fresh packaged ledger did not use the release bootstrap" >&2
  exit 1
}
echo "==> sidecar ready after $((SECONDS - ready_started))s"

echo "==> supabase password grant"
auth_response="$(curl --fail --silent --show-error \
  "${SMOKE_SUPABASE_URL}/auth/v1/token?grant_type=password" \
  -H "apikey: ${SMOKE_SUPABASE_KEY}" \
  -H "Content-Type: application/json" \
  --data "$(jq -cn --arg email "$SMOKE_EMAIL" --arg password "$SMOKE_PASSWORD" \
    '{email: $email, password: $password}')")"
access_token="$(jq -er '.access_token' <<<"$auth_response")"

echo "==> POST /auth/session"
curl --fail --silent --show-error \
  -c "$cookie_jar" \
  -b "vestry_desktop_startup=${startup_token}" \
  -H "Authorization: Bearer ${access_token}" \
  -H "Content-Type: application/json" \
  -X POST "http://127.0.0.1:${smoke_port}/auth/session" >/dev/null

echo "==> GET /auth/me capability contract"
auth_me_response="$(curl --fail --silent --show-error \
  -b "$cookie_jar" \
  -b "vestry_desktop_startup=${startup_token}" \
  "http://127.0.0.1:${smoke_port}/auth/me")"
jq -e \
  '.authenticated == true
   and .capabilities.dream_profile == true' \
  <<<"$auth_me_response" >/dev/null

echo "==> GET /memory/dream/profile"
dream_profile_response="$(curl --fail --silent --show-error \
  -b "$cookie_jar" \
  -b "vestry_desktop_startup=${startup_token}" \
  "http://127.0.0.1:${smoke_port}/memory/dream/profile")"
jq -e \
  '.user_id | type == "string"' \
  <<<"$dream_profile_response" >/dev/null

echo "==> GET /memory/status"
memory_status_response="$(curl --fail --silent --show-error \
  -b "$cookie_jar" \
  -b "vestry_desktop_startup=${startup_token}" \
  "http://127.0.0.1:${smoke_port}/memory/status")"
jq -e \
  '(.v2_consolidated_threads | type == "number") and (.v2_ready | type == "boolean")' \
  <<<"$memory_status_response" >/dev/null

echo "==> GET /ledgers"
ledger_response="$(curl --fail --silent --show-error \
  -b "$cookie_jar" \
  -b "vestry_desktop_startup=${startup_token}" \
  "http://127.0.0.1:${smoke_port}/ledgers")"
jq -e '.items | type == "array"' <<<"$ledger_response" >/dev/null

echo "==> POST /accounts/ seeded currency path"
account_response="$(curl --fail --silent --show-error \
  -b "$cookie_jar" \
  -b "vestry_desktop_startup=${startup_token}" \
  -H "X-Vestry-User: 1" \
  -H "Content-Type: application/json" \
  -X POST "http://127.0.0.1:${smoke_port}/accounts/" \
  --data "$(jq -cn '{
    name: "Vestry packaged smoke cash",
    account_type: "asset",
    currency_code: "HKD",
    opening_balance: 123.45
  }')")"
jq -e \
  '.success == true
   and .account.name == "Vestry packaged smoke cash"
   and .account.currency_code == "HKD"' \
  <<<"$account_response" >/dev/null

echo "==> GET /accounts/ verifies persisted seeded data"
accounts_response="$(curl --fail --silent --show-error \
  -b "$cookie_jar" \
  -b "vestry_desktop_startup=${startup_token}" \
  "http://127.0.0.1:${smoke_port}/accounts/")"
jq -e \
  'any(.data[]; .name == "Vestry packaged smoke cash" and .currency_code == "HKD")' \
  <<<"$accounts_response" >/dev/null

smoke_month="$(date +%Y-%m)"
smoke_date="$(date +%F)"
echo "==> GET /budgets/plan"
budget_response="$(curl --fail --silent --show-error \
  -b "$cookie_jar" \
  -b "vestry_desktop_startup=${startup_token}" \
  "http://127.0.0.1:${smoke_port}/budgets/plan?month=${smoke_month}&as_of_date=${smoke_date}")"
jq -e \
  '.availability == "available" or .availability == "unavailable"' \
  <<<"$budget_response" >/dev/null

echo "==> GET /agents/sessions"
sessions_response="$(curl --fail --silent --show-error \
  -b "$cookie_jar" \
  -b "vestry_desktop_startup=${startup_token}" \
  "http://127.0.0.1:${smoke_port}/agents/sessions?limit=25")"
jq -e \
  'if type == "array" then true else error("session history response must be an array") end' \
  <<<"$sessions_response" >/dev/null

echo "==> smoke OK"
