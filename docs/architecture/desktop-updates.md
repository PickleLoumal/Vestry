# Desktop updates

One signed application version owns Electron, frontend, Python and dependency
versions. electron-updater 6.8.9 supplies download/hash/signature validation and
Squirrel.Mac supplies native installation. Do not replace this with another runtime
code loader or an application-owned installer.

## State ownership

`updater.ts`: idle → checking → downloading → staging → ready → draining →
handing-off. The wrapper's update-downloaded only identifies the cached archive;
macOS native update-downloaded establishes readiness. Events for another candidate
are ignored. One check/download promise and one install promise prevent concurrent
operations. An asynchronous failure releases installation state and restores the
runtime. Security/permission errors suspend background retries; transient failures
back off. Manual retry is available. Sleep resume and periodic checks share the
same owner. The default release-check interval is one hour.

Main-process bootstrap defers updater initialization and shares its promise with
the settings IPC read. Settings therefore wait for initialization instead of
storing a transient unsupported snapshot. The native dynamic import of
`electron-updater` must read `default.autoUpdater`: its CommonJS getter is not a
named ESM export. Initialization failures are reported separately from development
builds and installations that explicitly disable updates.

Only an in-flight initialization is cached. Failure releases it and schedules
the same initializer after 30 seconds, with exponential backoff capped at five
minutes. A manual check cancels that delay and joins any active initialization;
there is still only one updater controller. Failure publishes a retryable status,
the native menu remains actionable, and Settings exposes Retry update check.
Successful recovery unlocks an already-mounted settings page. Shutdown prevents
initialization retries from creating a controller and clears pending retry timers.

Background download and native preparation follow the automatic-download preference.
On macOS, manual checks open the AppKit update window and present the version and
release notes before downloading. The same window shows download bytes/progress,
native preparation, and Install and Relaunch. Ordinary quit still installs a
prepared update without relaunching. Clicking install performs no network lookup
for a newer candidate. A small journal records prepared
versions; only a matching bundle whose backend reaches readiness confirms success.
The journal is diagnostic, never authority to bypass native readiness on relaunch.

## Native macOS presentation

`native/update-ui/main.swift` uses AppKit controls in a small accessory application.
`native-update-ui.ts` exchanges JSON lines over its private stdin/stdout pipes.
The helper owns presentation only; `updater.ts` remains the single owner of
checking, downloads, cancellation, native readiness and installation. There is no
Sparkle feed or second installer. The helper starts only when a window is needed,
uses the host app's icon, follows the system appearance, and exits when the parent
pipe closes. A helper failure does not reset a download or installation.

Both the application menu and Settings can reopen the active native window.
macOS suppresses the renderer update Toast. The native automatic-download checkbox
writes the existing preferences file and notifies an open Settings page.
Skip This Version persists independently per channel in `skipped-updates.json`;
manual checks can still show that version. Remind Me Later suppresses prompts for
that candidate for the current app session. Cancel while checking dismisses that
check's result and prevents it from starting a download; Cancel while downloading
uses electron-updater's CancellationToken and returns to an undownloaded candidate.
Native staging cannot be cancelled and offers Close instead.

`prepare-resources.sh` compiles the helper for the build architecture with macOS 12
as its deployment target. electron-builder includes the helper app under
`Resources/native`; the existing recursive Mach-O/bundle signing pass signs it
before the enclosing application. `prepare-update-manifest.mjs` embeds the complete
version's canonical changelog in `releaseNotes`, without build provenance text.
Older manifests without notes show an explicit unavailable message.

Source tests and Swift type checking do not establish rendered layout, signing,
or installed-upgrade acceptance. Validate all native phases in a built app, then
run the existing signed upgrade drill before release.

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
native-vs-wrapper readiness, repeated events, install single flight, no restart
network requests, asynchronous native failure recovery, busy exit cancellation,
retaining the current backend PID, orderly launcher/child shutdown, real Uvicorn
SIGTERM return, channel feed resolution and old-patch inclusion.

The startup regression harness executes the production initializer and settings
IPC callback with the real `electron-updater` dependency and native dynamic
imports. Only Electron's host services are mocked, so CommonJS interoperability
and settings reads during initialization are covered before release.

`e2e-full-update.mjs <isolated-app> <artifacts> <home> <probe> <old-version>
<new-version> <quit|install>` drives an explicitly isolated signed-package drill.
Use a `com.vestry.upgradeprobe.*` bundle identifier and a signed test-only entry
that restores the isolated home after native relaunch. Configure an explicit
fixture API credential; the product does not enable development bearer fallback.
The E2E public updater config also isolates downloads: electron-updater does not
derive its cache from Electron userData. Reserve space on both the bundle volume
and the system volume used by Squirrel staging and rollback.
It verifies automatic readiness, both exit modes, preserved ledger/upload data,
checksums, application signature integrity and differential transfer. Python session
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
[Electron autoUpdater](https://www.electronjs.org/docs/latest/api/auto-updater).
REA observations and limitations are retained in the 20261019 audit artifact.
