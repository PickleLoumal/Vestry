#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$DESKTOP_DIR/.." && pwd)"

API_PORT="${VESTRY_DESKTOP_API_PORT:-8642}"
DATA_HOME="${HOME}/Library/Application Support/Vestry-Dev"
RENDERER_HOST="${VESTRY_DESKTOP_RENDERER_HOST:-localhost}"
REQUESTED_RENDERER_PORT="${VESTRY_DESKTOP_RENDERER_PORT:-5173}"
RENDERER_PATH="${VESTRY_DESKTOP_RENDERER_PATH:-/quant}"
DESKTOP_STARTUP_TOKEN_FILE="${HOME}/Library/Application Support/Vestry-Dev/desktop_startup_token"
if [[ "$RENDERER_PATH" != /* ]]; then
  RENDERER_PATH="/${RENDERER_PATH}"
fi

# Electron's single-instance lock is acquired only after the renderer starts.
# Own the complete dev runtime first so a duplicate launch cannot create a
# second Vite optimizer or a second renderer against the same persisted auth.
if [[ "${VESTRY_DESKTOP_DEV_RUNTIME_LOCKED:-}" != "1" ]]; then
  exec bash \
    "$SCRIPT_DIR/with-dev-runtime-lock.sh" \
    "$DATA_HOME/dev-runtime.lock" \
    "$SCRIPT_DIR/dev.sh" \
    "$@"
fi

vite_pid=""

kill_api_port_listeners() {
  # Dev Electron restarts intentionally leave the sidecar alive. When the
  # whole `npm run dev` stack exits, reap whatever still owns the API port.
  local pids
  pids="$(lsof -nP -iTCP:"${API_PORT}" -sTCP:LISTEN -t 2>/dev/null || true)"
  if [[ -n "$pids" ]]; then
    # shellcheck disable=SC2086
    kill $pids 2>/dev/null || true
  fi
}

kill_detached_sidecars() {
  # A Uvicorn reload supervisor can remain alive after its worker dies. In
  # that state it no longer appears as a listening PID, so identify only the
  # sidecar owned by this dev home/port and terminate its detached group.
  local pids
  pids="$(pgrep -f -- "-m vestry.desktop.serve --home ${DATA_HOME} --port ${API_PORT}" 2>/dev/null || true)"
  if [[ -n "$pids" ]]; then
    local pid
    while IFS= read -r pid; do
      [[ -z "$pid" ]] && continue
      kill -TERM -- "-${pid}" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    done <<< "$pids"
  fi
}

cleanup() {
  if [[ -n "$vite_pid" ]] && kill -0 "$vite_pid" 2>/dev/null; then
    kill "$vite_pid" 2>/dev/null || true
    wait "$vite_pid" 2>/dev/null || true
  fi
  kill_api_port_listeners
  kill_detached_sidecars
}

trap cleanup EXIT INT TERM

renderer_ready() {
  curl -fsS --max-time 2 "${RENDERER_ORIGIN}/" >/dev/null 2>&1
}

pick_renderer_port() {
  local candidate
  for candidate in $(seq "$REQUESTED_RENDERER_PORT" $((REQUESTED_RENDERER_PORT + 20))); do
    local origin="http://${RENDERER_HOST}:${candidate}"
    if ! curl -fsS --max-time 1 "${origin}/" >/dev/null 2>&1; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

RENDERER_PORT="$(pick_renderer_port)"
RENDERER_ORIGIN="http://${RENDERER_HOST}:${RENDERER_PORT}"
RENDERER_URL="${RENDERER_ORIGIN}${RENDERER_PATH}"

if [[ "$RENDERER_PORT" != "$REQUESTED_RENDERER_PORT" ]]; then
  echo "Renderer port ${REQUESTED_RENDERER_PORT} is already in use; using ${RENDERER_PORT}"
fi

echo "Starting Vite renderer at ${RENDERER_ORIGIN}"
(
  cd "$REPO_ROOT/frontend"
    VITE_VESTRY_RUNTIME_MODE=local_app \
    VITE_LOCAL_API_URL="http://127.0.0.1:${API_PORT}" \
    VESTRY_ADMIN_PROXY_TARGET="http://127.0.0.1:${API_PORT}" \
    VESTRY_DESKTOP_STARTUP_TOKEN_FILE="$DESKTOP_STARTUP_TOKEN_FILE" \
    npm run dev -- --host "$RENDERER_HOST" --port "$RENDERER_PORT" --strictPort
) &
vite_pid="$!"

for _ in {1..150}; do
  if renderer_ready; then
    break
  fi
  if ! kill -0 "$vite_pid" 2>/dev/null; then
    wait "$vite_pid"
    exit 1
  fi
  sleep 0.2
done

if ! renderer_ready; then
  echo "Vite renderer did not become ready at ${RENDERER_ORIGIN}" >&2
  exit 1
fi

echo "Starting Electron shell; API proxy target is http://127.0.0.1:${API_PORT}"
cd "$DESKTOP_DIR"
VESTRY_DESKTOP_DEV=1 \
  VESTRY_DESKTOP_API_PORT="$API_PORT" \
  VESTRY_DESKTOP_RENDERER_URL="$RENDERER_URL" \
  npx tsup --watch src --onSuccess "electron ."
