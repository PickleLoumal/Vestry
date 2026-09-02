#!/usr/bin/env bash
set -euo pipefail

if [[ "$#" -lt 2 ]]; then
  echo "Usage: $0 <lock-directory> <command> [args...]" >&2
  exit 64
fi

lock_directory="$1"
shift
owner_file="${lock_directory}/pid"
child_pid=""

read_owner_pid() {
  local owner_pid=""
  if [[ -f "$owner_file" ]]; then
    read -r owner_pid < "$owner_file" || true
  fi
  printf '%s' "$owner_pid"
}

owner_is_alive() {
  local owner_pid="$1"
  [[ "$owner_pid" =~ ^[0-9]+$ ]] && kill -0 "$owner_pid" 2>/dev/null
}

acquire_lock() {
  mkdir -p "$(dirname "$lock_directory")"
  if mkdir "$lock_directory" 2>/dev/null; then
    printf '%s\n' "$$" > "$owner_file"
    return 0
  fi

  # A live owner may be between the atomic mkdir and pid write. Observe the
  # directory briefly before classifying it as stale.
  local owner_pid=""
  for _ in 1 2 3; do
    owner_pid="$(read_owner_pid)"
    if owner_is_alive "$owner_pid"; then
      echo "Vestry desktop dev runtime is already running (PID ${owner_pid})." >&2
      return 1
    fi
    sleep 0.05
  done

  rm -f "$owner_file"
  if ! rmdir "$lock_directory" 2>/dev/null || ! mkdir "$lock_directory" 2>/dev/null; then
    echo "Unable to acquire Vestry desktop dev runtime ownership." >&2
    return 1
  fi
  printf '%s\n' "$$" > "$owner_file"
}

release_lock() {
  local owner_pid
  owner_pid="$(read_owner_pid)"
  if [[ "$owner_pid" == "$$" ]]; then
    rm -f "$owner_file"
    rmdir "$lock_directory" 2>/dev/null || true
  fi
}

forward_signal() {
  local signal="$1"
  if [[ -n "$child_pid" ]] && kill -0 "$child_pid" 2>/dev/null; then
    kill "-${signal}" "$child_pid" 2>/dev/null || true
  fi
}

acquire_lock
trap release_lock EXIT
trap 'forward_signal INT' INT
trap 'forward_signal TERM' TERM

VESTRY_DESKTOP_DEV_RUNTIME_LOCKED=1 "$@" &
child_pid="$!"
set +e
wait "$child_pid"
status="$?"
set -e
exit "$status"
