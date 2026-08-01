#!/usr/bin/env bash

set -euo pipefail

readonly LINEAR_RELEASE_CLI_VERSION="0.15.0"
readonly LINEAR_RELEASE_CLI_SHA256="f241e9e22df568927da3d30027d1d71c6eb6ce00829ae0a7dc644001f7b7d8d7"
readonly LINEAR_ISSUE_PATTERN='\b(VES-[0-9]+)\b'

: "${RUNNER_TEMP:?RUNNER_TEMP is required}"
: "${LINEAR_RELEASE_NAME:?LINEAR_RELEASE_NAME is required}"
: "${LINEAR_RELEASE_VERSION:?LINEAR_RELEASE_VERSION is required}"
: "${LINEAR_RELEASE_URL:?LINEAR_RELEASE_URL is required}"
: "${LINEAR_ACCESS_KEY:?LINEAR_ACCESS_KEY is required}"

github_token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
test -n "$github_token" || {
  echo "GITHUB_TOKEN or GH_TOKEN is required" >&2
  exit 1
}

cli="${RUNNER_TEMP}/linear-release-${LINEAR_RELEASE_CLI_VERSION}"
dry_run_log="${RUNNER_TEMP}/linear-release-dry-run.jsonl"
sync_log="${RUNNER_TEMP}/linear-release-sync.jsonl"
trap 'rm -f "$cli" "$dry_run_log" "$sync_log"' EXIT

curl -fsSL \
  -H "Authorization: Bearer ${github_token}" \
  "https://github.com/linear/linear-release/releases/download/v${LINEAR_RELEASE_CLI_VERSION}/linear-release-darwin-arm64" \
  -o "$cli"
printf '%s  %s\n' "$LINEAR_RELEASE_CLI_SHA256" "$cli" | shasum -a 256 --check
chmod +x "$cli"

release_args=(
  "--issue-pattern=${LINEAR_ISSUE_PATTERN}"
  "--name=${LINEAR_RELEASE_NAME}"
  "--release-version=${LINEAR_RELEASE_VERSION}"
  "--link=GitHub Release=${LINEAR_RELEASE_URL}"
)

dry_run_output="$(
  "$cli" sync --dry-run --json "${release_args[@]}" 2>"$dry_run_log"
)"
cat "$dry_run_log" >&2
jq -e . >/dev/null <<<"$dry_run_output"
jq -e \
  'select(
    .level == "info"
    and (.msg | startswith("[dry-run] Would sync release "))
    and (.msg | test(": issues \\[[^]]+\\]"))
  )' \
  "$dry_run_log" >/dev/null || {
    echo "Linear release dry-run did not discover any VES issues; refusing to sync an empty release" >&2
    exit 1
  }

output="$(
  "$cli" sync --json "${release_args[@]}" 2>"$sync_log"
)"
cat "$sync_log" >&2
jq -e . >/dev/null <<<"$output"
jq -e \
  'select(
    .level == "info"
    and (.msg | startswith("Synced to release "))
    and (.msg | test(": issues \\[[^]]+\\]"))
  )' \
  "$sync_log" >/dev/null || {
    echo "Linear release sync completed without reporting associated VES issues" >&2
    exit 1
  }
echo "$output"
