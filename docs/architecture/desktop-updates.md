# Desktop updates

One signed application version owns Electron, frontend, Python and dependency
versions. On macOS, Sparkle 2.10.1 owns checks, downloads, Ed25519 verification,
installation and the standard update UI. There is no application-owned installer
or custom update window.

## Native macOS presentation and ownership

`native/sparkle/updater.mm` is a Node-API module loaded in Electron's main
process. It creates `SPUStandardUpdaterController` with Sparkle's standard user
driver and no user-driver delegate. Sparkle owns all layout, typography, buttons,
release-note rendering, progress, cancellation, skipping and reminders.
`src/updater.ts` projects native delegate events to Settings and diagnostic logs;
it does not download or install updates. Download byte progress is displayed by
Sparkle; the Settings projection only records the download phase.

Both the application menu and Settings call the same native controller. Manual
checks reopen Sparkle's active window. Sparkle's scheduler owns automatic checks
and downloads. There is no second Electron/Squirrel updater in the running app.
`electron-updater` remains a development dependency solely to test the feed that
already-released legacy clients consume.

Sparkle persists automatic-check/download preferences in native user defaults.
The old JSON preferences are imported once; later launches read Sparkle's values.
Native checkbox changes update the existing Settings IPC mirror. The existing
JSON file continues to persist the selected beta/stable channel. Channel changes
are rejected while an update session is active. Previous custom-window skipped
versions are not imported; Sparkle owns new skip/reminder decisions.

The standard installer asks NSApplication to quit. Electron's existing
`bindQuitLifecycle` drains the runtime and can veto termination during data
operations. The Sparkle controller stays alive through application exit so
install-on-quit continues to work. A prepared-version journal remains diagnostic;
only a matching new bundle whose backend reaches readiness confirms success.

Startup is deferred until the renderer bootstrap. Settings reads await that
same initialization. Failed initialization is reported distinctly from a
non-packaged development build and retried with the existing bounded backoff.
Development runs intentionally do not load the native updater or replace the
source/development Electron installation.

## Packaging and publication

`native/sparkle/release.json` pins the official distribution and SHA-256.
`fetch-sparkle.sh` verifies the archive. `prepare-sparkle.sh` builds the ABI-stable
Node-API module, copies Sparkle with its symlinks, and includes its license.
`configure-sparkle.cjs` runs after packaging and before signing; it embeds the
production `SUPublicEDKey`, feed URL and initial defaults. The signing scan covers
Sparkle's nested XPC bundles as well as its framework and native executables.

The release workflow requires `SPARKLE_PUBLIC_KEY` and `SPARKLE_PRIVATE_KEY`.
The private key is passed to Sparkle's official `sign_update` tool over stdin.
`prepare-sparkle-appcast.mjs` independently verifies the resulting archive
signature against the key embedded in the candidate app before writing
`appcast.xml`. The appcast uses immutable versioned ZIP URLs and native Markdown
release notes. It is uploaded to both the version release and `channel-beta` or
`channel-stable`, with read-back verification.

The existing percentage rollout remains a percentage: the appcast carries
`vestry:rolloutPercentage`, and a persistent native random bucket gates the item
through Sparkle's `shouldProceedWithUpdate` delegate. It is not translated to
Sparkle's different, time-based phased-rollout setting. A migration gets a new
Sparkle cohort bucket.

Keep publishing `beta-mac.yml`/`latest-mac.yml` and ZIP blockmaps for released
Squirrel clients. This is the named compatibility consumer; remove those assets
and the legacy feed tests only when support for all pre-Sparkle versions ends.
The published-baseline drill detects the baseline engine: legacy clients must
still demonstrate their differential download; Sparkle clients must install the
signed ZIP. Both paths verify installed version, Apple signature, ledger/upload
retention and healthy-boot receipt. Sparkle delta generation is not enabled.

Native syntax checks and adapter tests do not establish Electron native-module
loading, rendered windows, signing/notarization or installed upgrades. A signed
packaged run must validate those boundaries before release.

## Runtime lifecycle

`RuntimeLifecycle` owns normal quit and explicit update shutdown. It closes backend
admission using the installation-bound startup token. Existing requests and work
finish; new HTTP work/WS turns/background scheduling are rejected or deferred.
Busy work gets a bounded opportunity to finish. If still busy, exit is aborted,
admission resumes, and the current process is preserved. This deliberately does
not cancel an active financial transaction or claim every model turn has a durable
mid-turn checkpoint.

A 25-second shared deadline is passed as a remaining budget. The ASGI resource
cleanup reserves time for PostgreSQL. The Electron manager signals the launcher
only. DesktopServer returns normally after SIGTERM cleanup, then the launcher
stops its owned PostgreSQL child. Session-wide termination remains crash/orphan
recovery, not the normal update path. Failure to exit or a nonzero launcher exit
cancels installation. Recovery never starts a second backend while the old session
still owns processes and never reuses a changed app bundle.

Electron before-quit is intercepted once, drain is awaited, then app.quit resumes.
Explicit installation drains before quitAndInstall. Async EventEmitter handlers
are not treated as awaitable native shutdown hooks. app.exit is not the normal
completion path. A failed native handoff is timed and diagnosed; a changed bundle
requires reopening rather than starting code from an uncertain installation.

## Release and migration

- Standard generic feeds: GitHub release assets under `channel-beta/beta-mac.yml`
  and `channel-stable/latest-mac.yml`. They reference immutable `vX.Y.Z` artifacts
  with absolute URLs. Signed ZIPs and blockmaps remain versioned.
- Keep version-tag manifests for old clients. Publish/verify all artifacts before
  advancing the channel manifest; read back the manifest. Never overwrite an
  existing versioned binary with different bytes.
- The business-update publisher/workflow/loader and TUF-only dependencies are
  removed. Before publication, the release guard checks that all published legacy
  business source commits are included in the full-release source history.
- Do not destroy remote old feeds or local active caches as part of migration.
  The new app always uses its signed bundled Python code. Legacy cache reclamation
  is deferred until ownership and rollback retention can be proven, not guessed.
- Existing migration backups and rollback remain authoritative. Binary fallback
  does not imply arbitrary database-schema rollback compatibility.

## Validation

Tests load TypeScript in memory without creating a product build. Coverage includes
native event projection, Settings preferences, startup retries, update receipt
recording, busy exit cancellation, orderly runtime shutdown, appcast XML and
Ed25519 verification, signing discovery and legacy feed resolution.

The startup regression harness executes the production initializer, menu and
settings IPC callback with a native binding fixture. Native compilation and
packaged acceptance are separate checks.

`e2e-full-update.mjs <isolated-app> <artifacts> <home> <probe> <old-version>
<new-version> <quit|install>` drives an explicitly isolated signed-package drill.
Use a `com.vestry.upgradeprobe.*` bundle identifier and a signed test-only entry
that restores the isolated home after native relaunch. Configure an explicit
fixture API credential; the product does not enable development bearer fallback.
The drill uses an isolated data home and a loopback appcast with the unchanged
signed candidate archive. Legacy baselines also isolate their electron-updater
cache. Reserve space on both the bundle volume and system temporary volume.
It verifies automatic readiness, both exit modes, preserved ledger/upload data,
checksums and application signature integrity. Legacy baselines additionally
verify differential transfer. Python session
probes use both `-I` and `-B`: isolated mode ignores cache environment variables,
so bytecode must be disabled explicitly to keep the signed bundle immutable. It requires prepared signed packages; running
unit tests does not establish installed upgrade success. Published migration and
real signed-package acceptance remain release gates.

`verify-published-upgrade.mjs <candidate-artifacts> <candidate-version> <probe>
[baseline-version]` is the pre-publication gate. It verifies the prior public ZIP
against its public manifest, extracts it without editing or re-signing, verifies
its signature and notarization receipt, and runs `e2e-full-update.mjs` in published
baseline mode against the exact signed candidate ZIP. Authentication uses the
release smoke account; no development authentication bypass is enabled. The
ordinary-quit path reopens the new bundle with the same isolated data home and
verifies versions, native staging, ledger/upload preservation, SHA-512 and signing.
The report records baseline/candidate provenance. A broken previous updater fails
this gate; a rebuilt old-version fixture is not an acceptable substitute.

Published-baseline mode deliberately uses ordinary quit plus isolated reopen.
Automatic native relaunch does not guarantee preservation of the test environment;
explicit Restart to Update remains a separate isolated-signing drill. Neither
fixture evidence nor clean-install success proves an unmodified public upgrade.

Research: [Linear](https://linear.app/docs/get-the-app),
[Sparkle programmatic setup](https://sparkle-project.org/documentation/programmatic-setup/),
[Sparkle publishing](https://sparkle-project.org/documentation/publishing/).
REA observations and limitations are retained in the 20261019 audit artifact.
