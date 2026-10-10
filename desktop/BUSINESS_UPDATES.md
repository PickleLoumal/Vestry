# Signed business updates

Installed 0.2.96 applications do not contain this loader. They need one complete
desktop upgrade. Subsequent compatible Python fixes use the business feed and
do not rebuild Electron, Python, PostgreSQL, native libraries, or the renderer.

The application checks every 60 seconds. It stages a complete compressed source
snapshot outside the signed app, verifies it through `tuf-js`, and closes new
runtime admission only when HTTP/WS work, Chat submissions, Memory tasks,
analysis processes and tracked background work are idle. The existing sidecar
owner restarts the same runtime against the selected code directory. A failed
or interrupted trial restores the previous code; it never restores/downgrades
the database. Offline startup uses the last verified archive.

The package has one fixed target name, `business.json.gz`. Its actual release
asset name is prefixed with the SHA-256 hash. TUF root/targets/snapshot/timestamp
metadata verify authenticity, lengths, hashes, expiry and monotonically
increasing versions. The root is bundled into the signed desktop application.
JSON/gzip source snapshots avoid archive extraction and symlink/path traversal.
Downloads and expanded packages have explicit size limits.

Transient network failures retry the complete verified download once, including
response-body timeouts after HTTP headers have arrived. Each fetch has a
30-second deadline, checks share one in-flight promise, and runtime admission
stays open until download and validation finish. Signature, hash, expiry,
rollback and compatibility failures do not use this network retry. A failed
check leaves the active code in place and a subsequent poll can try again.

The desktop updater uses a single GitHub metadata provider through the supported
custom-provider interface. It selects app release tags and requests only the
configured beta/stable manifest, without a fallback channel. Each complete
metadata request, including its response body, retries once for a transient
transport or server error. Permanent HTTP errors and invalid metadata fail
immediately, preserving the original failure. Both update paths share the same
transport-error classification. Release-note and asset parsing, blockmap URLs,
rollout, signatures, differential downloads and installation continue to use
`electron-updater`. This replaces the earlier default-channel override, which
still retried permanent failures through the upstream catch-all fallback.

## Publication

The full release workflow creates the initial business feed before publishing
the app. `Signed desktop business update` subsequently publishes from `main`
on a GitHub-hosted Linux runner. Its `app_version` selects an already-released
bootstrap tag. It checks runtime/dependency/schema fingerprints, compares real
OpenAPI exports and runs focused regressions before signing. Runtime, schema or
API changes require a full release. Application version labels are normalized
out of compatibility hashes; dependency and API changes are not.

Each app version and channel has a separate repository directory represented by
the public release tag `business-<channel>-<app-version>`. These intentionally
non-SemVer tags are skipped by the pinned Electron updater's explicit beta
channel selection; they are prereleases and never marked latest. All versioned
metadata and hashed payloads are immutable. `timestamp.json` is uploaded last.

Both workflows use `desktop/scripts/publish-business-release.mjs`. A failed
GitHub query or missing `gh` stops publication; only a successful inventory can
establish that an asset is absent. Existing immutable assets must match their
local SHA-256, and uploads are read back before publishing the timestamp. An
identical retry is a no-op; older timestamps or changed bytes at the same
timestamp version are rejected. Publication does not require `rg`.

The six-hour schedule refreshes snapshot/timestamp metadata for all existing
business feeds without reauthorizing or resigning their code. Root/targets
expire after one year, snapshot after seven days, timestamp after two days.
Refresh runs use Node only and skip `setup-uv` entirely, including its post-job
cache save. Manual dispatch with `refresh_only: true` exercises the same path;
ordinary code publication retains Python setup, dependency caching and tests.
Renew the trust root offline before expiry; do not replace a released root asset.
`node desktop/scripts/business-updates.mjs renew-root <current-public-root> <offline-key-directory> <new-public-root>`
increments its version, retains the same authorized keys and verifies both the
old and new root authority before writing. Commit the renewed public metadata
for the publisher; it uploads the new numbered root without clobbering the old
one. Renewal preserves runtime compatibility; changing keys or thresholds
requires a complete desktop release under the current compatibility policy.
Preserve the root signing key offline and keep recoverable copies of the
online-role credentials. The schedule and code publisher serialize globally.
Only expired snapshot metadata older than eight days is retired after a new
timestamp is published. Roots, targets and code archives remain immutable.
This prevents scheduled freshness updates from exhausting GitHub's
[1000 assets per release limit](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases).

Secrets in the private `PickleLoumal/Vestry` repository:

- `BUSINESS_UPDATES_TARGETS_KEY`: authorizes code snapshots.
- `BUSINESS_UPDATES_SNAPSHOT_KEY`: signs the metadata snapshot.
- `BUSINESS_UPDATES_TIMESTAMP_KEY`: signs short-lived freshness metadata.

The root private key stays in the ignored, mode-0700
`desktop/.business-update-keys/` directory. Only public root metadata belongs
in Git and application resources. The publisher uses Node cryptography and
official TUF models/canonical JSON; it has no custom signature algorithm.

Sentry events retain the desktop release and add `business_bundle` and
`business_source_sha`. Local update logs record activation, deferred work,
signature/download rejection, and failure recovery.

## Verification

`node --test desktop/test/business-publisher.test.cjs` runs the real publisher
and signer against an isolated GitHub CLI fixture, including first/repeated
publication, API/tool failures, immutable collisions and freshness renewal.
It runs in both scheduled and manual business-update jobs before signing.
`pytest -q tests/test_business_update_workflow.py` checks the CI conditions and
executes the workflow shell boundaries with failed dependency/query fixtures.

`node --test desktop/test/business-updates.test.cjs` uses an actual HTTPS
repository and official signing/verifying libraries. It covers immutable
snapshots, tampering, signature/rollback rejection, compatibility, traversal,
busy work, failed startup and offline selection.

`node desktop/scripts/e2e-business-updates.mjs <isolated-app> <keys> <external-work-root>`
runs an actual packaged Electron application with embedded PostgreSQL. The app
must be under the work root, have Supabase/telemetry disabled, and expose the
test-only hold route added in its isolated source fixture. It creates a real
ledger account, waits for a real in-flight request, activates code, forces a
candidate startup failure and verifies recovery plus offline restart. The
isolated app/home are retained for diagnosis. Test signing does not establish
Developer ID, notarization or Gatekeeper acceptance.

`node desktop/scripts/e2e-full-update.mjs <installed-app> <zip-directory> <isolated-home> <work-root>`
drives the actual Electron updater with old/new ZIPs and blockmaps, serves HTTP
byte ranges, and verifies installation/relaunch, reconstructed SHA-512 and
ledger/file preservation. Install the old fixture from its DMG first. Its
dedicated home must be baked into both test builds because the native updater
relaunches through Launch Services. Use a temporary installation on the same
volume as macOS's temporary directory; retain build assets on the external
runner volume. Approve the actual Download/Restart dialogs in the test app.
These test builds use a distinct bundle identifier and local test signing.

The headless E2E hook can select a loopback app-update feed or a local HTTPS
business feed and trust its fixture CA. It is gated by CI, a dedicated data
home and `VESTRY_DESKTOP_UPDATE_E2E=1`; it cannot replace the embedded TUF root.

Official reference contracts:

- [TUF specification](https://theupdateframework.github.io/specification/latest/)
- [Official JavaScript implementation](https://github.com/theupdateframework/tuf-js)
- [Pinned Mac updater](https://github.com/electron-userland/electron-builder/blob/electron-updater%406.8.9/packages/electron-updater/src/MacUpdater.ts)
