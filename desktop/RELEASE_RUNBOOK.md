# Vestry Desktop release runbook

The root `VERSION` file is the single application version source. Before a
release, run `node desktop/scripts/sync-release-version.mjs X.Y.Z`, review and
commit the resulting `VERSION`, Python metadata, desktop package, and lockfile
changes. Do not create the Git tag manually. Release CI checks—rather than
rewrites—every version source and the packaged `CFBundleShortVersionString`.
Only after the signed DMG passes the isolated runtime checks does CI create
the immutable private-source tag `vX.Y.Z`. A failed build therefore does not
consume a version. Never move or reuse a tag that CI has created.

The private `PickleLoumal/Vestry` repository remains the source of truth for
code, commits, pull requests, and immutable source
tags. Signed artifacts and updater manifests are published only to the public
`PickleLoumal/Vestry-Releases` repository using the repository secret
`RELEASES_GITHUB_TOKEN`. That fine-grained token must be restricted to the
public release repository with `Contents: Read and write`.

Release CI constructs `app-config.json` from the independent public endpoint
secrets `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`,
`VITE_SENTRY_DSN`, `SENTRY_DESKTOP_DSN`, and `SENTRY_SIDECAR_DSN`. Do not add
or restore an aggregate `DESKTOP_APP_CONFIG_JSON` secret: hand-edited JSON
makes quoting and control-character corruption a release-time failure mode.

## Release evidence

Review the full commit messages and tree diff between the previous verified
source tag and the intended release SHA using the [Git handoff](../.agents/skills/vestry-workflow/release-handoff.md).
The candidate `VERSION` must have one matching entry in the
[product changelog](../frontend/src/pages/ChangelogPage/data.ts).
Preflight renders that entry with the full source SHA using
`desktop/scripts/render-changelog-release-notes.mjs`.

Record the Actions run URL and attempt with the signed source SHA. For
recovery, record any newer tooling SHA separately. Verify the immutable
source tag, public DMG and ZIP, Sparkle feed and channel rollout against the
intended release. Retain the verification results and cleanup outcome in
the handoff. Planning documents and task identifiers are never build inputs.

## Self-hosted release runner

The complete `Desktop Release` workflow runs on the repository-scoped
`[self-hosted, macOS, ARM64, vestry-release]` runner. The Mac mini runner,
workspace, deterministic runtime cache, and notarization recovery state live
under the external-volume isolation root:

```text
/Volumes/Pickle Samsung SSD/.vestry-release-runner/
```

The repository Actions variable defines
`VESTRY_RELEASE_ROOT=/Volumes/Pickle Samsung SSD/.vestry-release-runner`.
The root, cache, and per-release state directories must remain mode `0700`.
Do not move them into the source checkout, the internal system disk, or the
normal Vestry application data directory.

macOS does not allow `launchd` to execute an ad-hoc-signed binary directly from
this removable volume, even when that external binary appears in Full Disk
Access. This Mac therefore uses the background-only
`~/Applications/Vestry Runner Launcher.app`, whose executable is hard-coded to
start only this runner path. Full Disk Access is enabled for that dedicated
launcher—not `/bin/bash`, Terminal, or `Runner.Listener`—and the user
LaunchAgent is:

```text
~/Library/LaunchAgents/actions.runner.PickleLoumal-Vestry.vestry-macmini-release.plist
```

The launcher is the only runner component on the internal disk. Its logs live
under `~/Library/Logs/Vestry Runner/`; the runner installation, workspace,
cache, and recovery state remain isolated on the external volume.

This runner is dedicated to the private `PickleLoumal/Vestry` repository and
the `vestry-release` label. The workflow rejects every ref except `main` and
has no pull-request trigger. Do not add the label to a general-purpose runner
or execute fork/PR code on this machine. Developer ID and Apple API credentials
continue to come from GitHub Secrets; the external cache/state directories
contain no credential or plaintext secret.

The persistent runner does not imply persistent test data. Packaged runtime
smoke tests use a new temporary home, and the installed-upgrade probe sets
`VESTRY_DESKTOP_DATA_HOME` plus `VESTRY_DESKTOP_HEADLESS=1`. A release must
never read or modify the user's real `Application Support/Vestry`.

## Beta release

1. Run the `Desktop Release` workflow with channel `beta`. For the first
   rollout, set the staged percentage to 10. The single macOS job validates the
   unified SemVer, requires `main`, and refuses a tag already owned by another
   commit.
2. The macOS job assembles the runtime and performs a real embedded
   PostgreSQL startup plus `vector` extension probe before signing. It then
   signs and writes the exact signed App archive plus notarization receipt to
   the external per-commit/channel recovery directory before submitting it to
   Apple.
3. CI must pass desktop type checks/tests, desktop renderer contract checks,
   Python package checks, release-contract tests, signing,
   notarization, update-manifest checksum validation, and packaged-sidecar
   startup, authenticated session exchange, and a basic ledger read. Runtime
   dependencies are audited at `high`; the complete tree, including
   pinned CI-only packaging tools, is audited at `critical`. These audits run
   independently on dependency PRs and daily in `Dependency Audit`, not on the
   release critical path. Review its findings before merging dependency changes.
   Build-tool advisories
   must not be force-fixed through an unsupported downgrade or cross-major
   override. The release-critical renderer Vitest files run serially with
   their normal per-test timeout; do not restore file-level parallelism or hide
   a flaky release gate behind a longer timeout.
   The final DMG installation owns Gatekeeper and runtime smoke checks. The
   published N-1 upgrade owns Electron launch, new-build readiness, authenticated
   ledger preservation and post-startup signature verification; there is no
   separate weaker probe that only waits for PostgreSQL files to appear.
4. `notarytool submit --no-wait` still uploads the complete archive before it
   returns a submission ID. The submit child process therefore has no arbitrary
   ten-minute timeout; the enclosing release job is the upload bound. Apple
   status polling may then continue for up to six hours on the self-hosted
   runner without consuming GitHub-hosted minutes. If the job is interrupted,
   rerun the workflow for the same commit and channel. It verifies the
   persisted archive SHA-256, restores the identical signed App, and resumes
   the recorded submission ID without rebuilding, resigning, or submitting a
   duplicate.
5. In the same macOS job, CI builds and mounts the DMG, validates
   Gatekeeper/notarization, starts the packaged sidecar in an isolated
   temporary home, authenticates, reads a ledger, and launches Electron
   headlessly. No multi-gigabyte private Actions artifact is uploaded or
   downloaded between jobs.
6. CI snapshots the verified DMG, ZIP, legacy blockmap, channel YAML, signed
   appcast and any delta alongside the Apple receipt before uploading. Resume
   with the same source, channel, baseline and rollout. CI verifies the cached
   hashes and repeats the signature and upgrade checks. In the matching
   unpublished draft it replaces incomplete or mismatched assets, then checks
   the complete remote inventory against the local sizes and SHA-256 digests
   before publishing. Published assets are immutable.
   If an upload connection drops, CI checks the same draft and retries only
   outstanding files once.
7. CI checks that the live channel still matches the upgrade baseline, uploads
   the YAML and appcast, and compares both downloads with the local files.
   After readback it caches the published ZIP for the next drill and creates
   the immutable source tag. Only successful publication and tagging release
   the recovery archive, cached packages, receipt and log. If only cleanup
   failed, run `desktop-release-finalize.yml` from `main` with the original
   version, source SHA, channel, run ID and attempt. It verifies the tag and
   public assets before cleaning and cannot publish.
8. Observe startup, migration backup, update download, crash-free sessions,
   and support reports for at least 24 hours before increasing the rollout to
   50%, then 100%.

## Temporary files and recovery

The signing job reclaims its probe after success, failure or cancellation.
Failed attempts keep reports and logs in `probes/<run>-<attempt>/u`, including
`home/logs`. Installed test applications, upgrade archives, disposable test
data and detached disk images can be recreated. The separate `state/` directory
holds the signed archive and Apple receipt needed for a retry.

After an abrupt stop the next serialized run checks for pending probes marked
by this repository. Unmarked directories, active applications and mounted
images require inspection. Keep diagnostic files private.

## Required N-1 to N update drill

The workflow prepares the unchanged published baseline in the external probe before
packaging. A stopped download retains completed ranges in the external cache. The
upgrade drill rechecks the archive against the public manifest before launch.

The workflow runs `verify-published-upgrade.mjs` before publishing any release
or advancing a channel feed, including a requested 100% rollout. It uses the
previous channel manifest and its unchanged signed ZIP as the baseline. Both the
baseline and candidate hashes, versions, and the native installation/data checks
are recorded under the external release probe directory. A failure blocks
publication. Do not replace a failing published baseline
with a rebuilt fixture carrying the same version number.

The explicit `upgrade_internal_install` workflow input is an operator-authorized
exception for runners where native ShipIt cannot replace an application on a
removable volume. Only the unchanged test application uses a fresh
`~/Applications/.vestry-upgrade-*` directory on the system temporary volume;
archives, data, downloads, and reports remain under the external probe root.
All upgrade gates still run. `upgrade-installation.json` records the exact path;
cleanup removes only the owned test installation.
This verifies the normal internal-disk installation; it does not establish that
cross-volume upgrades work. The default remains the external installation.

For additional acceptance before widening a beta rollout:

1. On a clean supported Mac, install the previous signed beta and create a
   representative local ledger plus one uploaded file.
2. Export an encrypted backup and verify that it can be selected for restore.
3. Publish the new beta at 10%, launch the old build, and confirm it reads the
   channel-beta `beta-mac.yml` feed. Download and native staging run in the
   background. Confirm no download prompt appears and the optional restart
   action becomes available only after native staging finishes.
4. Confirm the downloaded app is signed by the expected Developer ID. Test
   both normal quit followed by reopening and the optional Restart to Update
   action in separate isolated homes. Verify the new version, healthy backend,
   preserved ledger/upload, and pre-migration snapshot when the schema changed.
   Record drain, native handoff and healthy-start times separately.
5. Repeat once offline: the old build must continue to start and must not
   modify or remove the pending update.

## Stable channel

Stable builds use the same repository with updater channel `latest`, GitHub
release type `release`, and desktop app configuration channel `stable`.
Run `Desktop Release` with channel `stable` for the reviewed commit and a
new version. CI verifies the stable build, publishes it and reads back
`latest-mac.yml` and `appcast.xml` before tagging the source. Do not relabel
a beta artifact as stable.

## Rollback and hotfix

If Apple timestamp requests fail on the runner's VPN path but succeed on a
specific physical interface, dispatch with the optional
`timestamp_network_interface` input (for example `en1`, after verifying the
runner's interface). Set repository variable `VESTRY_TIMESTAMP_NETWORK_INTERFACE`
to retain the verified interface for subsequent releases; an explicit dispatch
input takes precedence. With neither configured, system routing is preserved.
This selects a path only for Apple RFC3161 timestamp
requests during signing. An ephemeral loopback relay forwards the original
request and response to `http://timestamp.apple.com/ts01` using that interface;
`codesign` still verifies Apple's signed timestamp. The relay closes on success
or failure. VPN, DNS, system routes, signing identity and notarization are
unchanged. Never disable
timestamps or reuse a failed/unsigned build to work around network failures.

All fixes ship in the signed full application. The separate Python business
loader and publisher are retired; see [desktop update architecture](../docs/architecture/desktop-updates.md).
Before publishing, the release guard checks that every published business
release source is an ancestor of this release so older hotfixes cannot be lost.

The runtime cache contains only Python, PostgreSQL/dylibs and the fixed Node
runtime. Its key uses the runtime lockfiles and assembly scripts, excluding
the application version-bearing `uv.lock`. Backend/renderer are always prepared
from the reviewed release source. A receipt validates the cached Node binary
before reuse. The tested Electron build and renderer typecheck are reused for
the same source SHA; signing, notarization and installed-runtime gates remain.

Pre-Sparkle clients require the ZIP blockmap for differential downloads. Their first update
after installing from DMG still needs the complete ZIP; subsequent updates can
reuse Electron updater's cached `update.zip`. Never promise differential
downloads to clients without that cache. New builds check hourly and on resume with throttling. Previously installed
builds retain their embedded update policy until upgraded.

Never downgrade the installed binary or database schema. If a release is bad:

1. Stop widening the staged rollout and mark the GitHub release as unavailable.
2. Fix forward from the affected tag and publish a higher patch version.
3. Keep migrations backward-compatible with the immediately previous app
   version whenever possible.
4. If a migration fails during startup, the launcher automatically restores
   the verified pre-migration snapshot and exits without opening the app. If a
   later defect requires manual recovery, restore that snapshot or a compatible
   encrypted export, then publish a forward repair migration.
5. Run the full N-1 to N drill before returning the rollout to 100%.


## Sparkle migration

macOS now uses Sparkle's unmodified standard UI and installer. Before building,
configure `SPARKLE_PUBLIC_KEY` (base64 Ed25519 public key) and the matching
`SPARKLE_PRIVATE_KEY` in the source repository's Actions secrets. Generate and
back up this production key pair with Sparkle's official `generate_keys`; never
commit the private key. Keep it stable across releases. Local packaging needs
`SPARKLE_PUBLIC_KEY`; appcast signing also needs the private key.

Resource assembly runs `prepare-sparkle.sh`. `afterPack` embeds the public key
before Apple signing. Sparkle `generate_appcast` signs the full ZIP and generates a signed delta from the published baseline. The release workflow verifies both signatures and checks the baseline actually installs its advertised asset.
Publish and read back `appcast.xml` together with the legacy channel YAML, DMG,
ZIP, generated delta and blockmap. Only the pre-Sparkle upgrade drill fetches and stages blockmaps.

Acceptance must include the standard Sparkle windows (manual check, current
version, available version/release notes, download, cancellation, install and
relaunch), the native automatic-download checkbox reflected in Settings, a
shutdown veto during backup/restore, normal quit installation, and a signed
published-baseline upgrade. Never use the development-build disabled notice as
acceptance evidence for the packaged updater. The current native adapter loads
only in packaged macOS apps.
