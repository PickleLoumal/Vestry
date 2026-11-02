---
name: vestry-desktop-release
description: Ship, monitor, recover, verify, and close out Vestry macOS desktop releases through Linear issues, sliced commits, PR merge, the self-hosted GitHub Actions workflow, Apple signing and notarization, public DMG/ZIP updater publication, staged beta or stable rollout, and recovery-safe cleanup. Use for requests to release or update Vestry, run or monitor desktop release workflows, diagnose slow/stuck notarization, resume an interrupted submission, verify Gatekeeper or packaged startup, publish download links, widen rollout, or reconcile an already-published release without rebuilding.
---

# Vestry Desktop Release

Ship one immutable Vestry macOS build from reviewed source to the public update
feed. Preserve user work, reuse a persisted Apple submission, and finish only
after the downloadable artifacts and installed runtime are independently
verified.

## Load Required Context

Read `.agents/skills/vestry-workflow/SKILL.md` completely before touching Git,
Linear, PRs, or release code. Its dirty-work, issue attribution, commit, PR,
merge, and validation rules remain authoritative.

Read these files before acting:

- `.github/workflows/desktop-beta.yml` — executable release source of truth.
- `.github/workflows/desktop-release-finalize.yml` — non-publishing
  reconciliation for a release whose assets already exist.
- `desktop/RELEASE_RUNBOOK.md` — channel, runner, update drill, and rollback
  policy.
- `desktop/scripts/notarize-macos.mjs` — persisted submission state contract.
- `tests/test_desktop_release_contract.py` — release invariants.

Read companion guidance as the task enters each phase:

- Before editing, committing, or opening a PR, read
  [references/preflight-git-linear.md](references/preflight-git-linear.md).
- Before starting or monitoring signing/notarization, read
  [references/notarization-recovery.md](references/notarization-recovery.md).
- Before declaring success, widening rollout, cleaning state, or returning
  links, read
  [references/verification-closeout.md](references/verification-closeout.md).

## Hard Invariants

1. Release only from `main`; require local `main` and `origin/main` to identify
   the same reviewed commit before dispatch.
2. Preserve every unrelated dirty hunk and local-only file. Stage only the
   release slice. Never restore hidden product fields or other user-owned UI.
3. Use `VERSION` as the single version source. Let CI create the immutable
   source tag only after the installed application passes.
4. Keep runner workspace, runtime cache, probes, and notarization recovery
   state under the configured external `VESTRY_RELEASE_ROOT`.
5. Never submit the same build to Apple twice. Once a state file contains a
   submission ID, resume and poll that ID for the same source SHA and channel.
   Do not rebuild, resign, rearchive, or invoke a second submit merely because
   Apple remains `In Progress`.
6. Never cancel or delete an Apple submission by deleting local state. Apple
   does not expose a supported cancellation operation. Retain incomplete state
   unless the user explicitly decides it is obsolete after a newer successful
   release.
7. Publish DMG, ZIP, and the channel manifest as one release unit to
   `PickleLoumal/Vestry-Releases`. Never edit only one asset.
8. Treat `beta` rollout percentage as update eligibility, not a different
   binary. Use the percentage requested by the user; do not silently default a
   small user base to staged rollout.
9. Do not call a release successful from Apple status alone. Require packaged
   Gatekeeper, embedded PostgreSQL/backend smoke, installed Electron launch,
   updater feed, public assets, immutable tag, and cleanup evidence.
10. Never expose credentials or secret values in logs, widgets, PR bodies, or
    final responses.

## Release State Machine

### 1. Establish Scope

- Inspect branch, HEAD, complete dirty diff, recent commits, open PRs, existing
  tags/releases, and active Actions runs.
- Decide whether this is:
  - a new version release;
  - a resume of the same source SHA/channel;
  - an already-published release requiring only finalization;
  - a forward hotfix requiring a higher patch version.
- Record the source SHA, version, channel, rollout, workflow run ID, run
  attempt, and Apple submission ID. Treat them as immutable identifiers.

### 2. Prepare Reviewed Source

- Map every dirty slice to an active Linear issue.
- Validate each slice proportionally; never use the release workflow as the
  first test of known-broken source.
- Create Conventional Commit slices with plain-text `VES-xxx` attribution,
  open a PR, wait for required checks, merge using repository policy, and
  delete only proven redundant branches.
- Sync local `main` by fast-forward without disturbing user-owned dirty files.

### 3. Preflight Release

- Confirm unified version metadata, public release repository visibility,
  required icon/update configuration, exact lockfile sources, secrets
  presence, external runner availability, and absence of a conflicting tag.
- Confirm local development processes will not contend with the installed-app
  probe. Stop only the process the user authorized; do not kill unrelated
  services.
- Choose `beta` or `stable` and an explicit rollout percentage.

### 4. Dispatch Once

Run the checked-in `Linear Release` workflow from `main`. Capture its run URL
and identifiers immediately. Do not start another run while the current run is
healthy or while the same Apple submission remains active.

The workflow owns:

```text
quality gates -> deterministic runtime -> build -> inside-out signing
-> persisted archive -> Apple submission/polling -> staple -> DMG/ZIP
-> manifest -> Gatekeeper/runtime/GUI probes -> public release -> source tag
-> Linear completion -> recovery cleanup
```

### 5. Monitor by Transition

- Report meaningful stage transitions, not repetitive polling output.
- Poll Apple at the workflow cadence. Prefer hourly user-facing updates during
  long healthy waits unless the user requests another interval.
- Distinguish GitHub job health, Apple submission health, runner health, and
  application verification. One green signal does not imply the others.
- Never claim the notarization wait consumes hosted macOS minutes when the job
  runs on the dedicated self-hosted runner.

### 6. Route Failures

- If failure occurs before Apple submit, fix source/workflow in a new
  Linear-attributed slice and rerun from the new reviewed commit.
- If a submission ID exists and status is healthy, preserve the same SHA,
  channel, archive digest, and submission ID; resume the persisted state.
- If Apple rejects the build, fetch its notarization log and fix the exact
  signing/content defect. A rejected build requires a new signed build and
  submission.
- If post-notarization verification fails, keep the accepted state and inspect
  the real packaged logs. Fix forward; never blame Apple for an app startup,
  updater, path, or runtime failure.
- If assets/tag already exist but Linear or cleanup fails, run
  `desktop-release-finalize.yml`. Do not rerun build/sign/notarization merely
  to make the old workflow badge green.

### 7. Close Out

- Run the read-only audit:

```bash
bash .agents/skills/vestry-desktop-release/scripts/audit-release.sh \
  --version X.Y.Z \
  --source-sha <sha> \
  --run-id <publishing-run-id> \
  --finalizer-run-id <finalizer-run-id-if-needed> \
  --channel beta \
  --rollout 100 \
  --run-attempt <actual-attempt> \
  --verify-zip-sha512 \
  --expect-clean
```

- Verify the release page and direct DMG, ZIP, and manifest URLs.
- Verify the source tag points to the published source SHA.
- Verify the completed release cleaned its exact source/channel state and
  run/attempt probe paths. Do not require the shared runner to be globally idle.
- Remove only exact completed recovery/probe paths after read-only resolution.
  Preserve incomplete submission records unless explicitly superseded.
- Confirm local `main` equals `origin/main`; remove only merged or otherwise
  proven redundant local/remote branches.
- Return clickable download links, workflow and PR links, channel/rollout,
  verification evidence, retained incomplete state, and unrelated dirty files.

## Stop Conditions

Stop and request direction when:

- version/channel/rollout intent is materially ambiguous;
- the release tag already points to another commit;
- the source tree contains overlapping user-owned changes that cannot be
  staged safely;
- credentials, Apple authorization, runner access, or repository permissions
  are missing;
- completing the task would require deleting an incomplete submission record,
  moving an immutable tag, downgrading a schema, or publishing a different
  binary under an existing version.
