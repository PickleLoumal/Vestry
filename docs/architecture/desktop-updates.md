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

Download and native preparation run automatically. No confirmation dialogs are
needed. Ready state offers an optional Restart to Update; ordinary quit installs
without relaunching. Clicking restart performs no network lookup for a newer
candidate. Manual checks still report results. A small journal records prepared
versions; only a matching bundle whose backend reaches readiness confirms success.
The journal is diagnostic, never authority to bypass native readiness on relaunch.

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

Research: [Linear](https://linear.app/docs/get-the-app),
[Electron autoUpdater](https://www.electronjs.org/docs/latest/api/auto-updater).
REA observations and limitations are retained in the 20261019 audit artifact.
