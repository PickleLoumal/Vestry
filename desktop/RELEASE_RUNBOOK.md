# Vestry Desktop release runbook

The root `VERSION` file is the single application version source. Before a
release, run `node desktop/scripts/sync-release-version.mjs X.Y.Z`, review and
commit the resulting `VERSION`, Python metadata, desktop package, and lockfile
changes. Do not create the Git tag manually. Release CI checks—rather than
rewrites—every version source and the packaged `CFBundleShortVersionString`.
Only after the signed DMG passes the clean-runner runtime checks does CI create
the immutable private-source tag `vX.Y.Z`. A failed build therefore does not
consume a version. Never move or reuse a tag that CI has created.

The private `PickleLoumal/Vestry` repository remains the source of truth for
code, commits, pull requests, Linear issue attribution, and immutable source
tags. Signed artifacts and updater manifests are published only to the public
`PickleLoumal/Vestry-Releases` repository using the repository secret
`RELEASES_GITHUB_TOKEN`. That fine-grained token must be restricted to the
public release repository with `Contents: Read and write`.

Release CI constructs `app-config.json` from the independent public endpoint
secrets `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`,
`VITE_SENTRY_DSN`, `SENTRY_DESKTOP_DSN`, and `SENTRY_SIDECAR_DSN`. Do not add
or restore an aggregate `DESKTOP_APP_CONFIG_JSON` secret: hand-edited JSON
makes quoting and control-character corruption a release-time failure mode.

## Beta release

1. Run the `Linear Release` workflow with channel `beta`. For the first
   rollout, set the staged percentage to 10. Its first job validates the
   unified SemVer and refuses a tag already owned by another commit.
2. The packaging job assembles the runtime and performs a real embedded
   PostgreSQL startup plus `vector` extension probe before signing. It then
   signs, notarizes, verifies, and uploads the DMG, ZIP, and updater manifest as
   one private workflow artifact.
3. CI must pass desktop type checks/tests, desktop renderer contract checks,
   dependency audits, Python package checks, release-contract tests, signing,
   notarization, update-manifest checksum validation, and packaged-sidecar
   startup, authenticated session exchange, and a basic ledger read. Runtime
   dependencies fail the release at `high`; the complete tree, including
   pinned CI-only packaging tools, fails at `critical`. Build-tool advisories
   must not be force-fixed through an unsupported downgrade or cross-major
   override.
4. A separate verification job downloads that exact workflow artifact, mounts
   the DMG, validates Gatekeeper/notarization, starts the packaged sidecar,
   authenticates, reads a ledger, and launches the Electron app. If this job
   fails, use **Re-run failed jobs**: the successful signed packaging job and
   its artifact are reused, so signing and notarization do not run again.
5. After those checks pass, CI publishes the DMG, ZIP, and `beta-mac.yml`
   together as a GitHub
   prerelease in the public `PickleLoumal/Vestry-Releases` repository. Do not
   upload or edit one of these files independently.
6. Only after the public release succeeds does CI create the immutable private
   source tag, then create or update the
   completed Linear release and attach the public download link.
7. Observe startup, migration backup, update download, crash-free sessions,
   and support reports for at least 24 hours before increasing the rollout to
   50%, then 100%.

## Required N-1 to N update drill

Before widening a beta rollout:

1. On a clean supported Mac, install the previous signed beta and create a
   representative local ledger plus one uploaded file.
2. Export an encrypted backup and verify that it can be selected for restore.
3. Publish the new beta at 10%, launch the old build, and confirm it reads the
   GitHub `beta-mac.yml` feed. The app must ask before downloading and again
   before restarting; withdrawing a release must therefore leave existing
   installs on their current version.
4. Confirm the downloaded app is signed by the expected Developer ID, choose
   restart, verify the app starts as the tagged version, a pre-migration
   snapshot exists when the schema changed, and the ledger/upload remain
   readable.
5. Repeat once offline: the old build must continue to start and must not
   modify or remove the pending update.

## Stable channel

Stable builds use the same repository with updater channel `latest`, GitHub
release type `release`, and desktop app configuration channel `stable`.
Promote a tested commit by running the Linear release workflow with channel
`stable`; after clean-runner verification it creates the new SemVer tag, waits
for the signed public release, and only then completes the Linear release. Do
not relabel a beta artifact as stable.

## Rollback and hotfix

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
