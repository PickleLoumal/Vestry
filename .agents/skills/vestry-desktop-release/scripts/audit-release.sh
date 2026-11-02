#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  audit-release.sh \
    --version X.Y.Z \
    --source-sha SHA \
    --run-id ID \
    [--finalizer-run-id ID] \
    --channel beta|stable \
    [--rollout 1..100] \
    --run-attempt N \
    [--source-repo OWNER/REPO] \
    [--release-repo OWNER/REPO] \
    [--release-root PATH] \
    [--verify-zip-sha512] \
    [--expect-clean]

Read-only audit of a Vestry desktop publishing run, public release assets,
updater manifest, immutable source tag, PR evidence, and local release state.
EOF
}

version=""
source_sha=""
run_id=""
finalizer_run_id=""
channel=""
rollout=""
run_attempt=""
source_repo="PickleLoumal/Vestry"
release_repo="PickleLoumal/Vestry-Releases"
release_root="${VESTRY_RELEASE_ROOT:-/Volumes/Pickle Samsung SSD/.vestry-release-runner}"
expect_clean="false"
verify_zip_sha512="false"

while (($#)); do
  case "$1" in
    --version) version="${2:-}"; shift 2 ;;
    --source-sha) source_sha="${2:-}"; shift 2 ;;
    --run-id) run_id="${2:-}"; shift 2 ;;
    --finalizer-run-id) finalizer_run_id="${2:-}"; shift 2 ;;
    --channel) channel="${2:-}"; shift 2 ;;
    --rollout) rollout="${2:-}"; shift 2 ;;
    --run-attempt) run_attempt="${2:-}"; shift 2 ;;
    --source-repo) source_repo="${2:-}"; shift 2 ;;
    --release-repo) release_repo="${2:-}"; shift 2 ;;
    --release-root) release_root="${2:-}"; shift 2 ;;
    --verify-zip-sha512) verify_zip_sha512="true"; shift ;;
    --expect-clean) expect_clean="true"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

for command_name in gh git awk grep curl openssl ps tail; do
  command -v "$command_name" >/dev/null || {
    echo "Missing required command: $command_name" >&2
    exit 2
  }
done

[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+([+-][0-9A-Za-z.-]+)?$ ]] || {
  echo "--version must be SemVer without a v prefix" >&2
  exit 2
}
[[ "$source_sha" =~ ^[0-9a-fA-F]{40}$ ]] || {
  echo "--source-sha must be a full 40-character commit SHA" >&2
  exit 2
}
[[ "$run_id" =~ ^[0-9]+$ ]] || {
  echo "--run-id must be numeric" >&2
  exit 2
}
if [[ -n "$finalizer_run_id" && ! "$finalizer_run_id" =~ ^[0-9]+$ ]]; then
  echo "--finalizer-run-id must be numeric" >&2
  exit 2
fi
[[ "$run_attempt" =~ ^[0-9]+$ ]] || {
  echo "--run-attempt is required and must be numeric" >&2
  exit 2
}
[[ "$channel" == "beta" || "$channel" == "stable" ]] || {
  echo "--channel must be beta or stable" >&2
  exit 2
}
if [[ -n "$rollout" ]]; then
  [[ "$rollout" =~ ^[0-9]+$ ]] && ((rollout >= 1 && rollout <= 100)) || {
    echo "--rollout must be an integer from 1 to 100" >&2
    exit 2
  }
fi

tag="v${version}"
manifest="$([[ "$channel" == "stable" ]] && echo latest || echo beta)-mac.yml"

run_status="$(gh run view "$run_id" --repo "$source_repo" --json status --jq .status)"
run_conclusion="$(
  gh run view "$run_id" --repo "$source_repo" --json conclusion --jq .conclusion
)"
run_head="$(gh run view "$run_id" --repo "$source_repo" --json headSha --jq .headSha)"
run_url="$(gh run view "$run_id" --repo "$source_repo" --json url --jq .url)"

printf 'workflow: %s (%s/%s)\n' "$run_url" "$run_status" "$run_conclusion"

publishing_job_id="$(
  gh api \
    "repos/${source_repo}/actions/runs/${run_id}/attempts/${run_attempt}/jobs" \
    --jq '.jobs[] | select(.name | startswith("Build, notarize, verify and publish")) | .id'
)"
[[ -n "$publishing_job_id" ]] || {
  echo "No publishing job exists in run $run_id attempt $run_attempt" >&2
  exit 1
}
publishing_log="$(
  gh run view "$run_id" \
    --repo "$source_repo" \
    --job "$publishing_job_id" \
    --log
)"
accepted_recovery="true"
for recovery_step in \
  "Validate requested Accepted recovery state" \
  "Require requested Accepted recovery"; do
  recovery_conclusion="$(
    gh api "repos/${source_repo}/actions/jobs/${publishing_job_id}" \
      --jq ".steps[] | select(.name == \"${recovery_step}\") | .conclusion" |
      tail -1
  )"
  if [[ "$recovery_conclusion" != "success" ]]; then
    accepted_recovery="false"
  fi
done
if [[ "$accepted_recovery" == "true" ]]; then
  awk -F '\t' -v source="$source_sha" '
    $2 == "Validate requested Accepted recovery state" &&
    index($0, "RELEASE_SOURCE_SHA: " source) { found = 1 }
    END { exit(found ? 0 : 1) }
  ' <<<"$publishing_log" || {
    echo "Accepted recovery log does not bind RELEASE_SOURCE_SHA to $source_sha" >&2
    exit 1
  }
fi
if [[ "$run_head" != "$source_sha" ]]; then
  [[ "$accepted_recovery" == "true" ]] || {
    echo "Publishing run head differs from the source without successful source-bound Accepted recovery gates" >&2
    exit 1
  }
  printf 'source binding: Accepted recovery %s -> %s\n' "$run_head" "$source_sha"
fi
grep -F \
  "VESTRY_RELEASE_PROBE_ROOT: ${release_root}/probes/${run_id}-${run_attempt}" \
  <<<"$publishing_log" >/dev/null || {
    echo "Publishing job log does not confirm release attempt $run_attempt" >&2
    exit 1
  }

finalizer_verified_tag="false"
if [[ "$run_conclusion" != "success" ]]; then
  [[ -n "$finalizer_run_id" ]] || {
    echo "Publishing run is not green; provide --finalizer-run-id" >&2
    exit 1
  }
  finalizer_status="$(
    gh run view "$finalizer_run_id" --repo "$source_repo" --json status --jq .status
  )"
  finalizer_conclusion="$(
    gh run view "$finalizer_run_id" --repo "$source_repo" --json conclusion --jq .conclusion
  )"
  finalizer_url="$(
    gh run view "$finalizer_run_id" --repo "$source_repo" --json url --jq .url
  )"
  printf 'finalizer: %s (%s/%s)\n' \
    "$finalizer_url" "$finalizer_status" "$finalizer_conclusion"
  [[ "$finalizer_status" == "completed" && "$finalizer_conclusion" == "success" ]] || {
    echo "Finalizer run is not successful" >&2
    exit 1
  }
  finalizer_verify_conclusion="$(
    gh run view "$finalizer_run_id" --repo "$source_repo" --json jobs \
      --jq '.jobs[].steps[] | select(.name == "Verify immutable tag and published assets") | .conclusion' |
      tail -1
  )"
  [[ "$finalizer_verify_conclusion" == "success" ]] || {
    echo "Finalizer did not successfully verify the immutable tag and published assets" >&2
    exit 1
  }
  finalizer_log="$(gh run view "$finalizer_run_id" --repo "$source_repo" --log)"
  finalizer_value() {
    local key="$1"
    awk -F '\t' -v key="$key" '
      index($0, key ":") {
        line = $0
        sub("^.*" key ":[[:space:]]*", "", line)
        if (!(line in seen)) {
          seen[line] = 1
          value = line
          count += 1
        }
      }
      END {
        if (count == 1) print value
        else exit 1
      }
    ' <<<"$finalizer_log"
  }
  finalizer_release_run_id="$(finalizer_value RELEASE_RUN_ID)"
  finalizer_release_attempt="$(finalizer_value RELEASE_RUN_ATTEMPT)"
  finalizer_release_source="$(finalizer_value RELEASE_SOURCE_SHA)"
  finalizer_release_version="$(finalizer_value RELEASE_VERSION)"
  finalizer_release_channel="$(finalizer_value RELEASE_CHANNEL)"
  [[ "$finalizer_release_run_id" == "$run_id" ]] || {
    echo "Finalizer targeted run ${finalizer_release_run_id:-missing}, not $run_id" >&2
    exit 1
  }
  [[ "$finalizer_release_attempt" == "$run_attempt" ]] || {
    echo "Finalizer targeted attempt ${finalizer_release_attempt:-missing}, not $run_attempt" >&2
    exit 1
  }
  [[ "$finalizer_release_source" == "$source_sha" ]] || {
    echo "Finalizer targeted source ${finalizer_release_source:-missing}, not $source_sha" >&2
    exit 1
  }
  [[ "$finalizer_release_version" == "$version" ]] || {
    echo "Finalizer targeted version ${finalizer_release_version:-missing}, not $version" >&2
    exit 1
  }
  [[ "$finalizer_release_channel" == "$channel" ]] || {
    echo "Finalizer targeted channel ${finalizer_release_channel:-missing}, not $channel" >&2
    exit 1
  }
  finalizer_verified_tag="true"
  unset finalizer_log
fi

required_steps=(
  "Submit and monitor Apple notarization"
  "Validate update metadata and staged rollout"
  "Verify release artifacts"
  "Install signed DMG for verification"
  "Verify downloaded signed application"
  "Smoke-test packaged local runtime"
  "Publish GitHub release and updater feed"
  "Finalize immutable source tag"
)
source_workflow="$(git show "${source_sha}:.github/workflows/desktop-beta.yml")"
# New releases prove Electron startup in the native upgrade drill. Older tagged
# workflows may also carry the separate PG-file launch probe.
if grep -F 'name: Launch installed application' <<<"$source_workflow" >/dev/null; then
  required_steps+=("Launch installed application")
fi
if grep -F 'name: Verify previous published app upgrades to this candidate' <<<"$source_workflow" >/dev/null; then
  required_steps+=("Verify previous published app upgrades to this candidate")
else
  grep -F 'name: Launch installed application' <<<"$source_workflow" >/dev/null || {
    echo "Tagged workflow has neither installed launch nor published upgrade evidence" >&2
    exit 1
  }
  echo "upgrade drill: historical workflow has no published-baseline gate; clean-install success is not upgrade evidence"
fi
for step_name in "${required_steps[@]}"; do
  conclusion="$(
    gh api "repos/${source_repo}/actions/jobs/${publishing_job_id}" \
      --jq ".steps[] | select(.name == \"${step_name}\") | .conclusion" |
      tail -1
  )"
  if [[ "$step_name" == "Finalize immutable source tag" &&
        "$conclusion" != "success" &&
        "$finalizer_verified_tag" == "true" ]]; then
    echo "Finalizer verified immutable source tag and assets after publishing-step failure"
    continue
  fi
  [[ "$conclusion" == "success" ]] || {
    echo "Required step is not successful: $step_name (${conclusion:-missing})" >&2
    exit 1
  }
done

notarization_started="$(
  gh api "repos/${source_repo}/actions/jobs/${publishing_job_id}" \
    --jq '.steps[] | select(.name == "Submit and monitor Apple notarization") | .started_at'
)"
notarization_completed="$(
  gh api "repos/${source_repo}/actions/jobs/${publishing_job_id}" \
    --jq '.steps[] | select(.name == "Submit and monitor Apple notarization") | .completed_at'
)"
notarization_events="$(
  awk -F '\t' \
    -v start="${notarization_started%Z}" \
    -v end="${notarization_completed%Z}" '
    substr($3, 1, 19) >= start &&
    substr($3, 1, 19) <= end &&
    ($0 ~ /Persisted Apple submission:/ ||
     $0 ~ /Resuming Apple notarization submission:/ ||
     $0 ~ /Apple notarization active:/ ||
     $0 ~ /Apple notarization heartbeat:.*status="Accepted"/ ||
     $0 ~ /Apple notarization complete:/ ||
     $0 ~ /Reused accepted and stapled application:/) {
      print
    }
  ' <<<"$publishing_log"
)"
if [[ "$accepted_recovery" == "true" ]] ||
   grep -F 'Reused accepted and stapled application:' <<<"$notarization_events" >/dev/null; then
  reused_submission_id="$(
    awk '
      /Reused accepted and stapled application:/ {
        line = $0
        sub(/^.*id=/, "", line)
        sub(/[[:space:]].*$/, "", line)
        print line
        exit
      }
    ' <<<"$notarization_events"
  )"
  [[ -n "$reused_submission_id" ]] || {
    echo "Accepted recovery log does not confirm reuse of an accepted and stapled application" >&2
    exit 1
  }
  if [[ "$accepted_recovery" != "true" ]]; then
    # A normal retry of the same source also restores an Accepted archive, but
    # intentionally does not run the explicit cross-head recovery gates.
    [[ "$run_head" == "$source_sha" ]] || {
      echo "Implicit Accepted retry must use the original source SHA" >&2
      exit 1
    }
    restore_step="$(
      gh api "repos/${source_repo}/actions/jobs/${publishing_job_id}" \
        --jq '.steps[] | select(.name == "Restore interrupted signed application") | [.conclusion, .started_at, .completed_at] | @tsv'
    )"
    IFS=$'\t' read -r restore_conclusion restore_started restore_completed <<<"$restore_step"
    [[ "$restore_conclusion" == "success" ]] || {
      echo "Accepted retry did not successfully verify and restore its signed archive" >&2
      exit 1
    }
    awk -F '\t' \
      -v start="${restore_started%Z}" -v end="${restore_completed%Z}" \
      -v submission="$reused_submission_id" '
      substr($3, 1, 19) >= start && substr($3, 1, 19) <= end &&
      index($0, "Restored persisted signed application: submission=" submission " archive=") {
        found = 1
      }
      END { exit(found ? 0 : 1) }
    ' <<<"$publishing_log" || {
      echo "Restored archive and reused Accepted submission IDs do not match" >&2
      exit 1
    }
  fi
  echo "notarization submission: $reused_submission_id (reused Accepted receipt)"
  printf '%s\n' "$notarization_events"
  unset publishing_log notarization_events
else
grep -F 'status="Accepted"' <<<"$notarization_events" >/dev/null || {
  echo "Publishing log does not contain an Accepted notarization heartbeat" >&2
  exit 1
}
grep -F 'Apple notarization complete:' <<<"$notarization_events" >/dev/null || {
  echo "Publishing log does not contain notarization completion" >&2
  exit 1
}
event_submission_id() {
  local marker="$1"
  awk -v marker="$marker" '
    index($0, marker) {
      line = $0
      sub(/^.*id=/, "", line)
      sub(/[[:space:]].*$/, "", line)
      print line
      exit
    }
  ' <<<"$notarization_events"
}
active_submission_id="$(event_submission_id 'Apple notarization active:')"
accepted_submission_id="$(
  event_submission_id 'Apple notarization heartbeat:'
)"
complete_submission_id="$(event_submission_id 'Apple notarization complete:')"
resumed_submission_id="$(
  event_submission_id 'Resuming Apple notarization submission:' || true
)"
[[ -n "$active_submission_id" &&
   "$active_submission_id" == "$accepted_submission_id" &&
   "$active_submission_id" == "$complete_submission_id" ]] || {
  echo "Apple active, Accepted, and complete submission IDs do not match" >&2
  exit 1
}
if [[ -n "$resumed_submission_id" &&
      "$resumed_submission_id" != "$active_submission_id" ]]; then
  echo "Resumed Apple submission ID does not match the active submission" >&2
  exit 1
fi
echo "notarization submission: $active_submission_id"
printf '%s\n' "$notarization_events"
unset publishing_log notarization_events
fi

asset_count="$(
  gh release view "$tag" --repo "$release_repo" --json assets --jq '.assets | length'
)"
source_workflow="$(git show "${source_sha}:.github/workflows/desktop-beta.yml")"
required_assets=(
  "Vestry-${version}-arm64.dmg"
  "Vestry-${version}-arm64.zip"
  "$manifest"
)
if grep -Fq 'zip.blockmap' <<<"$source_workflow"; then
  required_assets+=("Vestry-${version}-arm64.zip.blockmap")
fi
if grep -Fq 'prepare-sparkle-appcast.mjs' <<<"$source_workflow"; then
  required_assets+=("appcast.xml")
fi
expected_asset_count="${#required_assets[@]}"
[[ "$asset_count" == "$expected_asset_count" ]] || {
  echo "Expected $expected_asset_count release assets, found $asset_count" >&2
  exit 1
}
failed_assets="$(
  gh release view "$tag" --repo "$release_repo" --json assets \
    --jq '.assets[] | select(.state != "uploaded") | .name'
)"
[[ -z "$failed_assets" ]] || {
  echo "Release contains assets that are not uploaded:" >&2
  echo "$failed_assets" >&2
  exit 1
}

is_prerelease="$(
  gh release view "$tag" --repo "$release_repo" --json isPrerelease \
    --jq .isPrerelease
)"
if [[ "$channel" == "beta" ]]; then
  [[ "$is_prerelease" == "true" ]] || {
    echo "Beta release is not marked prerelease" >&2
    exit 1
  }
else
  [[ "$is_prerelease" == "false" ]] || {
    echo "Stable release is unexpectedly marked prerelease" >&2
    exit 1
  }
fi

assets="$(
  gh release view "$tag" --repo "$release_repo" --json assets --jq '.assets[].name'
)"
for asset_name in "${required_assets[@]}"; do
  grep -Fx "$asset_name" <<<"$assets" >/dev/null || {
    echo "Missing release asset: $asset_name" >&2
    exit 1
  }
done

remote_tag="$(
  git ls-remote "https://github.com/${source_repo}.git" "refs/tags/${tag}" |
    awk 'NR == 1 {print $1}'
)"
[[ "$remote_tag" == "$source_sha" ]] || {
  echo "Source tag $tag points to ${remote_tag:-missing}, not $source_sha" >&2
  exit 1
}

manifest_asset_api="$(
  gh release view "$tag" --repo "$release_repo" --json assets \
    --jq ".assets[] | select(.name == \"${manifest}\") | .apiUrl"
)"
manifest_content="$(
  gh api \
    -H "Accept: application/octet-stream" \
    "$manifest_asset_api"
)"
grep -Fx "version: ${version}" <<<"$manifest_content" >/dev/null || {
  echo "Updater manifest version does not match $version" >&2
  exit 1
}
grep -Fx "path: Vestry-${version}-arm64.zip" <<<"$manifest_content" >/dev/null || {
  echo "Updater manifest ZIP path is incorrect" >&2
  exit 1
}
manifest_zip_size="$(
  awk '/^[[:space:]]+size:/ {print $2; exit}' <<<"$manifest_content"
)"
release_zip_size="$(
  gh release view "$tag" --repo "$release_repo" --json assets \
    --jq ".assets[] | select(.name == \"Vestry-${version}-arm64.zip\") | .size"
)"
[[ "$manifest_zip_size" == "$release_zip_size" ]] || {
  echo "Updater manifest ZIP size does not match the published asset" >&2
  exit 1
}
manifest_zip_sha512="$(
  awk '/^[[:space:]]+sha512:/ {print $2; exit}' <<<"$manifest_content"
)"
[[ -n "$manifest_zip_sha512" ]] || {
  echo "Updater manifest does not contain a ZIP SHA-512" >&2
  exit 1
}
if [[ "$channel" == "beta" && -n "$rollout" ]]; then
  grep -Fx "stagingPercentage: ${rollout}" <<<"$manifest_content" >/dev/null || {
    echo "Updater rollout does not match $rollout" >&2
    exit 1
  }
fi

for asset_name in "${required_assets[@]}"; do
  public_url="https://github.com/${release_repo}/releases/download/${tag}/${asset_name}"
  curl -fsIL --max-time 30 -o /dev/null "$public_url" || {
    echo "Public asset URL is not anonymously reachable: $asset_name" >&2
    exit 1
  }
done

if [[ "$verify_zip_sha512" == "true" ]]; then
  public_zip_url="https://github.com/${release_repo}/releases/download/${tag}/Vestry-${version}-arm64.zip"
  public_zip_sha512="$(
    curl -fsSL "$public_zip_url" |
      openssl dgst -sha512 -binary |
      openssl base64 -A
  )"
  [[ "$public_zip_sha512" == "$manifest_zip_sha512" ]] || {
    echo "Public ZIP SHA-512 does not match the updater manifest" >&2
    exit 1
  }
  echo "zip sha512: verified"
else
  echo "zip sha512: not streamed (pass --verify-zip-sha512 for final handoff)"
fi

repository_key="${source_repo//\//-}"
state_dir="${release_root}/state/${repository_key}/${source_sha}/${channel}"
probe_dir="${release_root}/probes/${run_id}-${run_attempt}"

for local_path in "$state_dir" "$probe_dir"; do
  if [[ -e "$local_path" ]]; then
    echo "present: $local_path"
    if [[ "$expect_clean" == "true" ]]; then
      echo "Expected completed release path to be absent" >&2
      exit 1
    fi
  else
    echo "absent: $local_path"
  fi
done

process_snapshot="$(ps -axo pid=,comm=,args=)"
release_processes="$(
  awk -v root="$release_root" '
    index($0, root) > 0 &&
    ($0 ~ /Runner\.Worker/ || $0 ~ /Vestry\.app/ ||
     $0 ~ /vestry-sidecar/ || $0 ~ /postgres/) {
      print
      next
    }
    $0 ~ /notarytool/ { print }
  ' <<<"$process_snapshot"
)"
unset process_snapshot
if [[ -n "$release_processes" ]]; then
  echo "Release-related processes remain active:" >&2
  printf '%s\n' "$release_processes" >&2
  exit 1
fi

pull_requests="$(
  gh api "repos/${source_repo}/commits/${source_sha}/pulls" \
    --jq '.[] | select(.merged_at != null) | [.number, .title, .html_url] | @tsv'
)"
if [[ -n "$pull_requests" ]]; then
  while IFS=$'\t' read -r number title url; do
    printf 'pr: #%s %s (%s)\n' "$number" "$title" "$url"
  done <<<"$pull_requests"
else
  echo "pr: none associated with published source SHA"
fi

release_url="$(gh release view "$tag" --repo "$release_repo" --json url --jq .url)"
echo "release: $release_url"
for asset_name in "${required_assets[@]}"; do
  echo "asset: https://github.com/${release_repo}/releases/download/${tag}/${asset_name}"
done
echo "audit: passed"
