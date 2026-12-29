# Signing, Notarization, and Recovery

## Contents

1. Signing order and concurrency
2. Persisted state
3. Monitoring
4. Failure routing
5. Known non-Apple failure seams

## Signing Order and Concurrency

Respect Apple's inside-out signing requirement. Sign nested frameworks,
helpers, sidecars, runtimes, and other children before their containers and
the outer app.

This dependency order does not require unrelated leaf binaries at the same
depth to run serially. Keep bounded same-level concurrency only where the
checked-in signing implementation already proves targets independent. Never
parallelize a parent with its child, share mutable temporary keychain state, or
trade deterministic verification for speed.

After signing, verify the exact app before archiving. Persist the signed app
archive and its SHA-256 before Apple submission.

## Persisted State

The release workflow derives state from:

```text
${VESTRY_RELEASE_ROOT}/state/<owner-repo>/<source-sha>/<channel>/
  notarization.json
  Vestry.app.zip
  notarization-log.json
```

The state binds:

- source SHA;
- channel;
- archive SHA-256;
- Apple submission ID;
- timestamps and polling status;
- Accepted/stapled completion.

Never reuse state across another SHA or channel. Never edit a submission ID by
hand.

## Monitoring

Healthy `In Progress` means:

- the same submission ID remains recorded;
- `notarytool info` queries succeed;
- consecutive query failures remain zero or recover within the workflow's
  retry policy;
- no rejection log exists;
- the runner job remains alive or the persisted state is recoverable.

Apple has no published weekend shutdown and no supported submission
cancellation API. Long duration alone is not proof of manual review, deep
scanning, excessive submission throttling, or a local defect.

When investigating abnormal duration, check evidence instead of assuming:

1. list notarization history and count concurrent `In Progress` records;
2. confirm submission time, archive digest, team credentials, and query health;
3. compare the last fast accepted source with the first slow source;
4. inspect archive composition, unsigned/nested content, extended attributes,
   entitlements, hardened runtime, and signature validation;
5. inspect Apple status/community reports only as supporting context;
6. do not create a second submission as a diagnostic probe.

Prefer hourly user-facing updates during a long healthy wait. Preserve the
workflow's shorter internal poll cadence.

When state has already been cleaned, extract continuity from the exact
publishing job log rather than searching the repository:

```bash
job_id="$(
  gh run view <run-id> --repo PickleLoumal/Vestry --json jobs \
    --jq '.jobs[] | select(.name | startswith("Build, notarize, verify and publish")) | .databaseId'
)"
step_start="$(
  gh api repos/PickleLoumal/Vestry/actions/jobs/"$job_id" \
    --jq '.steps[] | select(.name == "Submit and monitor Apple notarization") | .started_at'
)"
step_end="$(
  gh api repos/PickleLoumal/Vestry/actions/jobs/"$job_id" \
    --jq '.steps[] | select(.name == "Submit and monitor Apple notarization") | .completed_at'
)"
gh run view <run-id> --repo PickleLoumal/Vestry --job "$job_id" --log |
  awk -F '\t' -v start="${step_start%Z}" -v end="${step_end%Z}" '
    substr($3, 1, 19) >= start &&
    substr($3, 1, 19) <= end &&
    ($0 ~ /Persisted Apple submission:/ ||
     $0 ~ /Resuming Apple notarization submission:/ ||
     $0 ~ /Apple notarization active:/ ||
     $0 ~ /Apple notarization heartbeat:.*status="Accepted"/ ||
     $0 ~ /Apple notarization complete:/)
  '
```

Use the exact notarization step timestamps from the job API because copied
self-hosted job logs may label the second tab-separated field `UNKNOWN STEP`.
Do not scrape submission-like text outside that time window from tests,
fixtures, source files, or unrelated jobs.

## Failure Routing

### Interrupted job, same healthy submission

Rerun the release workflow for the same source SHA and channel. It must:

- validate the persisted archive digest;
- restore the identical signed app;
- resume the recorded submission ID;
- skip runtime rebuild, Electron rebuild, and signing.

### Apple rejection

Fetch `notarytool log` for the exact submission. Fix the cited code-signing,
entitlement, hardened-runtime, bundle, or content issue. A changed app requires
a new reviewed commit, signed archive, and Apple submission.

### Local timeout while Apple remains active

Keep state. Do not delete the archive or receipt. Resume later. Treat timeout
as an observation boundary, not a rejection.

### Accepted but later workflow failure

Do not resubmit. Preserve Accepted/stapled state while diagnosing packaging,
manifest, Gatekeeper, installed runtime, GUI launch, publication, feed readback, tagging,
or cleanup. Fix forward and use the recovery/finalizer path appropriate
to whether assets already exist.

## Known Non-Apple Failure Seams

Check these before attributing a post-Accepted failure to notarization:

- signed app missing `Contents/Resources/app-update.yml`;
- updater feed points to the wrong owner/repository/channel;
- embedded PostgreSQL Unix socket path exceeds macOS limits on a long external
  runner path; prefer authenticated loopback TCP and disable unused sockets;
- Electron/Sentry initialization occurs after `app.ready`;
- telemetry IPC handler or preferences persistence is registered too late;
- launch probe reads the wrong `userData` or log path;
- probe timeout is shorter than cold external-volume startup;
- third-party composite actions use unquoted `{0}` script paths on an external
  volume whose name contains spaces.

Read the retained reports, `u/full-electron.log` and `u/home/logs` in the failed probe. Do not
mistake a developer app process or normal Homebrew PostgreSQL service for the
release probe.
