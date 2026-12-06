import { readWorkspaceState, writeWorkspaceState, visibleBounds, restorableRoute, type WorkspaceState } from './workspace-state'
import { waitForHealth } from './health'
import { startRendererServer } from './renderer-server'
import { installRendererRecovery } from './renderer-recovery'
import { randomBytes } from 'node:crypto'
import { chatGPTCredentialKey, applicationCredentialKey } from './credential-keystore'
import type { DesktopBackupStatus, DesktopBackupStage } from '../../packages/runtime-contracts/src/desktop-backup'
import { confirmUpdateBoot } from './update-journal'
import { parseUpdatePreferences, readUpdatePreferences, writeUpdatePreferences } from './update-preferences'
import { RuntimeLifecycle, bindQuitLifecycle } from './runtime-lifecycle'
import * as fs from 'node:fs'
import * as path from 'node:path'
import * as os from 'node:os'
import * as tls from 'node:tls'
import type * as SentrySdk from '@sentry/electron/main'
import {
  BrowserWindow,
  type IpcMainInvokeEvent,
  Menu,
  Tray,
  app,
  dialog,
  ipcMain,
  nativeImage,
  nativeTheme,
  screen,
  session,
  shell,
} from 'electron'
import { parseDiagnosticUser } from '../../packages/telemetry/sentry'
import { SentryEventPolicy } from '../../packages/telemetry/sentry-event-policy'
import { desktopSentryIntegrations } from './sentry-integrations'
import { desktopSentryDelivery } from './sentry-delivery'
import { buildDesktopCsp } from './csp'
import {
  type DesktopPreferences,
  type DesktopTelemetryPreferences,
  normalizeDesktopPreferences,
  normalizeTelemetryPreferences,
} from './desktop-preferences'
import { currentStatus, validateOnline } from './license'
import {
  EMPTY_MENU_BAR_SNAPSHOT,
  type MenuBarSnapshot,
  formatBudgetUsageHeadline,
  formatRecentChatLabel,
  formatRecentTransactionLabel,
  normalizeMenuBarSnapshot,
} from './menu-bar-content'
import {
  DESKTOP_NAVIGATION_CHANNELS,
  getDesktopNavigationState,
  goBackWithinApp,
  goForwardWithinApp,
} from './navigation'
import { loadAppConfig, repoRoot, resolveRuntimePaths } from './paths'
import { MessagesAccessGuide } from './messages-access'
import {
  desktopStartupCookieOrigins,
  encodeCorsAllowedOrigins,
  isLoopbackHttpUrl,
  isSafeExternalUrl,
  isTrustedRendererUrl,
  originOf,
} from './security'
import { SidecarManager, resolvePackagedApiPort, type SidecarStatus } from './sidecar'
import type { DesktopUpdateState, DesktopUpdateStatus } from './update-status'
import type { DesktopUpdaterController } from './updater'

const isHeadlessCi = process.env.CI === 'true' && process.env.VESTRY_DESKTOP_HEADLESS === '1'
const headlessCiDataHome = isHeadlessCi ? process.env.VESTRY_DESKTOP_DATA_HOME?.trim() : undefined

// The release probe can run while the developer is using Vestry on the same
// self-hosted Mac. Give the probe its own Chromium profile before Electron
// acquires the single-instance lock so an active dev/production instance
// cannot make the signed application exit before its sidecar is exercised.
if (headlessCiDataHome) {
  const resolvedHeadlessDataHome = path.resolve(headlessCiDataHome)
  app.setPath('userData', path.join(resolvedHeadlessDataHome, 'electron'))
  app.setAppLogsPath(path.join(resolvedHeadlessDataHome, 'logs'))
}

const runtimePaths = resolveRuntimePaths()
const appConfig = loadAppConfig(runtimePaths.appConfigFile)
// The configured SDK still initializes synchronously before Electron ready.
// Disabled builds have no reporting capability to initialize.
const Sentry: typeof SentrySdk | undefined = appConfig.sentry?.enabled && appConfig.sentry.desktopDsn
  ? require('@sentry/electron/main') : undefined
// Signed update E2E uses an isolated home and a local HTTPS fixture. It cannot
// override the trust root embedded in the app, or run against the user's home.
const updateE2EFile = isHeadlessCi && headlessCiDataHome
  ? path.join(path.resolve(headlessCiDataHome), 'update-test.json') : null
const updateE2E = updateE2EFile && process.env.VESTRY_DESKTOP_UPDATE_E2E === '1'
  ? JSON.parse(fs.readFileSync(updateE2EFile, 'utf8')) as {
    caFile: string; appRepositoryUrl?: string; visible?: boolean; action?: 'quit' | 'install'
  } : null
if (updateE2E) {
  if (path.dirname(path.resolve(updateE2E.caFile)) !== path.resolve(headlessCiDataHome!)) throw new Error('E2E CA must be inside its isolated home')
  tls.setDefaultCACertificates([...tls.getCACertificates('default'), fs.readFileSync(updateE2E.caFile, 'utf8')])
  if (updateE2E.appRepositoryUrl) {
    if (!isLoopbackHttpUrl(updateE2E.appRepositoryUrl)) throw new Error('Full-update E2E feed must be on loopback')
  }
}
let desktopStartupToken = ''
let runtimeLifecycle: RuntimeLifecycle | null = null
let updaterController: DesktopUpdaterController | null = null
let unbindQuitLifecycle: (() => void) | undefined

function runtimeIsStopping(): boolean { return runtimeLifecycle?.blocksWork ?? false }

function assertRuntimeAvailable(): void {
  if (runtimeIsStopping() || desktopBackupStatus.phase === 'running') throw new Error('Vestry is completing a runtime operation. Try again shortly.')
}
const DESKTOP_STARTUP_COOKIE = 'vestry_desktop_startup'

function ensureDesktopStartupToken(dataHome: string): string {
  const tokenFile = path.join(dataHome, 'desktop_startup_token')
  try {
    const existing = fs.readFileSync(tokenFile, 'utf8').trim()
    if (/^[0-9A-Za-z_-]{43}$/.test(existing)) {
      fs.chmodSync(dataHome, 0o700)
      fs.chmodSync(tokenFile, 0o600)
      return existing
    }
  } catch {
    // Create a new installation-bound token below.
  }
  fs.mkdirSync(dataHome, { recursive: true, mode: 0o700 })
  fs.chmodSync(dataHome, 0o700)
  const token = randomBytes(32).toString('base64url')
  fs.writeFileSync(tokenFile, `${token}\n`, { mode: 0o600 })
  fs.chmodSync(tokenFile, 0o600)
  return token
}

function validateBackupPassphrase(value: unknown): string {
  if (typeof value !== 'string' || value.length < 12 || value.length > 256) {
    throw new Error('Backup passphrase must contain 12 to 256 characters')
  }
  return value
}

function telemetryPreferencesFile(): string {
  return path.join(app.getPath('userData'), 'telemetry-preferences.json')
}

function readTelemetryPreferences(): DesktopTelemetryPreferences {
  try {
    return normalizeTelemetryPreferences(
      JSON.parse(fs.readFileSync(telemetryPreferencesFile(), 'utf-8'))
    )
  } catch {
    return normalizeTelemetryPreferences(null)
  }
}

function writeTelemetryPreferences(preferences: DesktopTelemetryPreferences): void {
  const normalized = normalizeTelemetryPreferences(preferences)
  const destination = telemetryPreferencesFile()
  const temporary = `${destination}.${process.pid}.tmp`
  fs.mkdirSync(path.dirname(destination), { recursive: true })
  fs.writeFileSync(temporary, JSON.stringify(normalized, null, 2), {
    mode: 0o600,
  })
  fs.renameSync(temporary, destination)
}

function desktopPreferencesFile(): string {
  return path.join(app.getPath('userData'), 'desktop-preferences.json')
}

function readDesktopPreferences(): DesktopPreferences {
  try {
    return normalizeDesktopPreferences(
      JSON.parse(fs.readFileSync(desktopPreferencesFile(), 'utf-8'))
    )
  } catch {
    return normalizeDesktopPreferences(null)
  }
}

function writeDesktopPreferences(preferences: DesktopPreferences): void {
  const normalized = normalizeDesktopPreferences(preferences)
  fs.mkdirSync(path.dirname(desktopPreferencesFile()), { recursive: true })
  fs.writeFileSync(desktopPreferencesFile(), JSON.stringify(normalized, null, 2), {
    mode: 0o600,
  })
}

let desktopSentryPolicy: SentryEventPolicy | undefined
let desktopDelivery: ReturnType<typeof desktopSentryDelivery> | undefined

function initializeDesktopSentry(): void {
  if (!Sentry || desktopSentryPolicy || !appConfig.sentry?.enabled || !appConfig.sentry.desktopDsn) {
    return
  }
  const reportFile = path.join(app.getPath('userData'), 'sentry-reported.json')
  const reportPolicy = new SentryEventPolicy({
    read: () => fs.existsSync(reportFile) ? fs.readFileSync(reportFile, 'utf8') : null,
    write: value => {
      fs.mkdirSync(path.dirname(reportFile), { recursive: true })
      fs.writeFileSync(reportFile + '.tmp', value, { mode: 0o600 })
      fs.renameSync(reportFile + '.tmp', reportFile)
    },
  })
  const delivery = desktopSentryDelivery(path.join(app.getPath('userData'), 'sentry', 'queue'),
    () => readTelemetryPreferences().crashReports, reportPolicy)
  desktopDelivery = delivery
  Sentry.init({
    dsn: appConfig.sentry.desktopDsn,
    environment: appConfig.sentry.environment ?? 'beta',
    release: `com.vestry.desktop@${app.getVersion()}`,
    sampleRate: 1,
    enableLogs: false,
    maxBreadcrumbs: 100,
    maxValueLength: 16384,
    normalizeDepth: 8,
    profilesSampleRate: 0,
    sendClientReports: true,
    sendDefaultPii: false,
    tracesSampleRate: 0,
    attachScreenshot: false,
    skipOpenTelemetrySetup: true,
    transport: Sentry.makeElectronOfflineTransport(delivery.observe(Sentry.makeElectronTransport)),
    transportOptions: {
      flushAtStartup: true,
      createStore: () => delivery.store,
      shouldSend: delivery.allowed,
      shouldStore: delivery.allowed,
    },
    integrations: desktopSentryIntegrations,
    beforeSend: (event, hint) => {
      if (!readTelemetryPreferences().crashReports) return null
      return reportPolicy.beforeSend(
        event as unknown as Record<string, unknown>, hint
      ) as unknown as typeof event
    },
  })
  desktopSentryPolicy = reportPolicy
  if (!readTelemetryPreferences().crashReports) {
    void delivery.revoke().catch(error => console.warn('Could not clear the Sentry queue', error))
  }
  delivery.onResume(() => { void Sentry.getClient()?.getTransport()?.flush() })
}

let mainWindow: BrowserWindow | null = null
let menuBarTray: Tray | null = null
let menuBarSnapshot: MenuBarSnapshot = EMPTY_MENU_BAR_SNAPSHOT
let sidecar: SidecarManager | null = null
let chatgptWrappingKey = ''
let applicationWrappingKey = ''
let backendFailureOwned = false
let backendAdmission: Promise<SidecarStatus> | undefined
let rendererServer: Awaited<ReturnType<typeof startRendererServer>> | undefined
let pendingNavigationPath: string | null = null
let desktopUpdateStatus: DesktopUpdateStatus = { phase: 'idle', sequence: 0 }
let desktopBackupStatus: DesktopBackupStatus = { phase: 'idle', sequence: 0 }

function publishBackupStatus(status: Omit<Exclude<DesktopBackupStatus, { phase: 'idle' }>, 'sequence'>): void {
  desktopBackupStatus = { ...status, sequence: desktopBackupStatus.sequence + 1 }
  const win = getLiveMainWindow()
  if (!win || win.webContents.isDestroyed()) return
  try {
    win.webContents.send('data-backup:status', desktopBackupStatus)
  } catch {
    // Renderer loss must not interrupt backup/rollback or backend restart.
    // The next renderer retrieves the retained status through IPC.
  }
}

// Matches the native inset used by Linear/Codex-style macOS window chrome.
// Keep traffic-light geometry in the main process; renderer layout consumes
// Electron's reported titlebar safe area instead of duplicating coordinates.
const MACOS_TRAFFIC_LIGHT_POSITION = { x: 18, y: 13 }

// ---------------------------------------------------------------------------
// Single instance
// ---------------------------------------------------------------------------

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  // Only the lock owner may open the disk queue. Sentry must register its
  // custom Electron protocol synchronously, before the app's ready event.
  initializeDesktopSentry()
  app.on('second-instance', () => {
    focusOrCreateMainWindow()
  })
}

// ---------------------------------------------------------------------------
// Window
// ---------------------------------------------------------------------------

let workspaceState: WorkspaceState = {}
let workspaceSaveTimer: ReturnType<typeof setTimeout> | undefined
const rendererBootstraps = new Map<number, (successful?: boolean) => void>()
const launchStartedAt = performance.now()
let updaterStartup: Promise<void> | null = null
let updaterStartupRetry: ReturnType<typeof setTimeout> | undefined
let updaterStartupFailures = 0
const MAX_UPDATER_STARTUP_ATTEMPTS = 5

function saveWorkspace(): void {
  if (workspaceSaveTimer) clearTimeout(workspaceSaveTimer)
  workspaceSaveTimer = undefined
  try { writeWorkspaceState(path.join(app.getPath('userData'), 'workspace-state.json'), workspaceState) }
  catch (error) { console.warn('[vestry] workspace state could not be saved', error) }
}

function scheduleWorkspaceSave(): void {
  if (workspaceSaveTimer) clearTimeout(workspaceSaveTimer)
  workspaceSaveTimer = setTimeout(saveWorkspace, 400)
}

async function startUpdaterAfterBootstrap(manual = false): Promise<void> {
  if (updaterController) return
  if (updaterStartup) return updaterStartup
  if (!manual && (updaterStartupRetry || updaterStartupFailures >= MAX_UPDATER_STARTUP_ATTEMPTS)) return
  const win = getLiveMainWindow()
  if (runtimeIsStopping() || !win) return
  const updateConfig = appConfig.updates
  if (!app.isPackaged || !updateConfig?.enabled) return
  clearTimeout(updaterStartupRetry)
  updaterStartupRetry = undefined
  updaterStartup = (async () => {
    try {
      const { setupAutoUpdater } = await import('./updater')
      if (runtimeIsStopping() || win.isDestroyed()) return
      if (process.platform !== 'darwin') throw new Error('This installation does not support Sparkle updates.')
      const native = require(path.join(process.resourcesPath, 'native', 'vestry-sparkle.node'))
      const controller = setupAutoUpdater({
        native,
        preferences: currentUpdatePreferences(),
        logFile: path.join(app.getPath('logs'), 'vestry-updates.log'),
        onFailure: (error, code) => Sentry?.captureException(error, {
          tags: { stage: 'desktop_update', error_code: 'desktop_update', cause_error_code: code },
        }),
        onRecovered: () => desktopSentryPolicy?.recovered('desktop_update'),
        onStatusChange: publishDesktopUpdateStatus,
        onPreferencesChange: preferences => {
          writeUpdatePreferences(updatePreferencesFile(), preferences)
          getLiveMainWindow()?.webContents.send('update:preferences', { ...preferences, supported: true })
        },
        ...(updateE2E?.appRepositoryUrl ? { probeFeed: new URL('appcast.xml', updateE2E.appRepositoryUrl).href } : {}),
      })
      if (runtimeIsStopping() || win.isDestroyed()) { controller.dispose(); return }
      updaterController = controller
      desktopSentryPolicy?.recovered('desktop_update_setup')
      updaterStartupFailures = 0
      publishDesktopUpdateStatus({ phase: 'idle' })
    } catch (error) {
      publishDesktopUpdateStatus({ phase: 'failed' })
      console.error('[vestry] desktop updater initialization failed', error)
      Sentry?.captureException(error, { tags: { stage: 'desktop_update_setup', error_code: 'desktop_update_setup' } })
      // A failed import/configuration is not permanent lack of update support.
      // Manual checks bypass this backoff and share the same in-flight attempt.
      updaterStartupFailures++
      if (!runtimeIsStopping() && updaterStartupFailures < MAX_UPDATER_STARTUP_ATTEMPTS) {
        const delay = 30_000 * 2 ** (updaterStartupFailures - 1)
        updaterStartupRetry = setTimeout(() => {
          updaterStartupRetry = undefined
          void startUpdaterAfterBootstrap()
        }, delay)
        updaterStartupRetry.unref()
      }
    }
  })().finally(() => {
    updaterStartup = null
    installApplicationMenu()
  })
  return updaterStartup
}

async function checkForApplicationUpdates(): Promise<void> {
  if (runtimeIsStopping()) throw new Error('Vestry is shutting down. Try again after reopening it.')
  await startUpdaterAfterBootstrap(true)
  if (!updaterController) throw new Error('The update service could not start. Please try again.')
  updaterController.checkForUpdates()
}

function updatePreferencesFile(): string {
  return path.join(app.getPath('userData'), 'update-preferences.json')
}

function currentUpdatePreferences() {
  return updaterController?.getPreferences() ?? readUpdatePreferences(updatePreferencesFile(), appConfig.updates?.channel === 'stable' ? 'stable' : 'beta')
}

function createWindow(): BrowserWindow {
  const win = new BrowserWindow({
    width: 1440,
    height: 900,
    ...visibleBounds(workspaceState.bounds, screen.getAllDisplays()),
    minWidth: 1024,
    minHeight: 640,
    show: false,
    // Use macOS' inset titlebar geometry instead of manually positioning the
    // traffic lights. This is the native layout used by desktop apps with a
    // compact, content-backed toolbar (for example Linear-style shells).
    titleBarStyle: 'hiddenInset',
    // Window Controls Overlay exposes env(titlebar-area-*) to the renderer so
    // the sidebar toggle and toolbar clear the native controls responsively.
    // hiddenInset keeps the native controls on the macOS system titlebar
    // centerline, so the desktop renderer uses the same compact 40px row.
    titleBarOverlay: { height: 40 },
    ...(process.platform === 'darwin'
      ? { trafficLightPosition: MACOS_TRAFFIC_LIGHT_POSITION }
      : {}),
    backgroundColor: workspaceState.backgroundColor ?? (nativeTheme.shouldUseDarkColors ? '#141414' : '#fcfcfc'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webviewTag: false,
      allowRunningInsecureContent: false,
      experimentalFeatures: false,
      // The authenticated SDK also serves local background Agent work.
      backgroundThrottling: false,
    },
  })

  const captureWindow = () => {
    if (win !== mainWindow || win.isDestroyed()) return
    workspaceState.bounds = win.getNormalBounds()
    workspaceState.maximized = win.isMaximized()
    scheduleWorkspaceSave()
  }
  win.on('resize', captureWindow)
  win.on('move', captureWindow)
  win.on('close', event => {
    captureWindow()
    if (win === mainWindow) saveWorkspace()
    // Packaged macOS keeps local agents alive in the Dock. Retain their existing
    // authenticated renderer too; quit/update still use RuntimeLifecycle.
    if (process.platform === 'darwin' && win === mainWindow && unbindQuitLifecycle && !runtimeIsStopping()) {
      event.preventDefault()
      win.hide()
    }
  })
  const contentsId = win.webContents.id
  win.once('closed', () => {
    rendererBootstraps.delete(contentsId)
    if (mainWindow === win) mainWindow = null
  })
  if (!isHeadlessCi || updateE2E?.visible) {
    win.once('ready-to-show', () => { if (win !== mainWindow) win.show() })
  }

  // Reuse the secured app window factory for same-app source links.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (isTrustedAppNavigationUrl(url)) {
      const child = createWindow()
      void child.loadURL(url)
      return { action: 'deny' }
    }
    openExternalSafely(url)
    return { action: 'deny' }
  })
  win.webContents.on('will-navigate', (event, url) => {
    if (!isTrustedRendererUrl(url, trustedRendererOrigins())) {
      event.preventDefault()
      openExternalSafely(url)
    }
  })
  const publishNavigationState = () => {
    if (win.isDestroyed() || !isTrustedAppNavigationUrl(win.webContents.getURL())) return
    if (win === mainWindow) {
      const route = restorableRoute(win.webContents.getURL())
      if (route) { workspaceState.route = route; scheduleWorkspaceSave() }
    }
    win.webContents.send(
      DESKTOP_NAVIGATION_CHANNELS.stateChanged,
      getDesktopNavigationState(win.webContents.navigationHistory, isTrustedAppNavigationUrl)
    )
  }
  win.webContents.on('did-navigate', publishNavigationState)
  win.webContents.on('did-navigate-in-page', publishNavigationState)
  const recovery = installRendererRecovery(win.webContents, {
    bootstrap: {
      isAppUrl: url => win === mainWindow && isTrustedAppNavigationUrl(url),
      hostReady: waitForBackendAdmission,
      ready: (successful) => {
        console.info(`[vestry] startup stage=${successful ? 'renderer_bootstrap' : 'renderer_recovery'} elapsed_ms=${Math.round(performance.now() - launchStartedAt)}`)
        if (!isHeadlessCi || updateE2E?.visible) {
          if (workspaceState.maximized && win === mainWindow) win.maximize()
          win.show()
        }
        if (successful && win === mainWindow) setImmediate(startUpdaterAfterBootstrap)
      },
      unavailable: () => {
        if (win.isDestroyed() || runtimeIsStopping()) return
        const url = getAppUrl(sidecar?.preferredApiPort() ?? null, workspaceState.route ?? '/overview')
        if (!url) return
        const href = url.replaceAll('&', '&amp;').replaceAll('"', '&quot;').replaceAll('<', '&lt;')
        const background = workspaceState.backgroundColor ?? '#fcfcfc'
        const html = `<!doctype html><meta charset="utf-8"><title>Vestry</title><body style="margin:0;background:${background};color:#888;font:16px system-ui;display:grid;place-content:center;height:100vh"><main><h1>Vestry could not open this page.</h1><p>Try loading the page again to continue.</p><a style="color:inherit" href="${href}">Reload page</a></main></body>`
        void win.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`).then(() => {
          if (!win.isDestroyed() && (!isHeadlessCi || updateE2E?.visible)) win.show()
        }).catch(error => console.error('[vestry] recovery page failed', error))
      },
    },
    canReload: () => !runtimeIsStopping() && !win.isDestroyed() &&
      isTrustedAppNavigationUrl(win.webContents.getURL()),
    report: (details) => {
      Sentry?.captureMessage('Renderer process exited', {
        level: 'error',
        tags: { reason: details.reason, exit_code: String(details.exitCode) },
        contexts: { renderer: { url: win.webContents.getURL() }, backend: { ...sidecar?.getStatus() } },
      })
    },
  })

  rendererBootstraps.set(win.webContents.id, recovery.bootstrapComplete)
  return win
}

function getLiveMainWindow(): BrowserWindow | null {
  const win = mainWindow
  return win && !win.isDestroyed() ? win : null
}

function publishDesktopUpdateStatus(state: DesktopUpdateState): void {
  desktopUpdateStatus = {
    ...state,
    sequence: desktopUpdateStatus.sequence + 1,
  } as DesktopUpdateStatus
  installApplicationMenu()
  // Explicit isolated signed-package drill only; never enabled in a user profile.
  if (state.phase === 'ready' && updateE2E?.action) {
    setImmediate(() => {
      if (updateE2E.action === 'quit') app.quit()
      else void updaterController?.install()
    })
  }
  const win = getLiveMainWindow()
  if (!win) return
  win.webContents.send('update:status', desktopUpdateStatus)
  win.setProgressBar(
    state.phase === 'downloading' ? Math.min(1, Math.max(0, state.percent / 100)) : -1
  )
}

function focusOrCreateMainWindow(navigationPath?: string): void {
  if (navigationPath) pendingNavigationPath = navigationPath
  const current = getLiveMainWindow()
  if (current) {
    const pendingPath = pendingNavigationPath
    if (
      pendingPath &&
      isTrustedRendererUrl(current.webContents.getURL(), trustedRendererOrigins())
    ) {
      current.webContents.send('navigation:open', pendingPath)
      pendingNavigationPath = null
    }
    if (current.isMinimized()) current.restore()
    current.show()
    current.focus()
    return
  }
  if (!app.isReady() || !sidecar) return

  const win = createWindow()
  mainWindow = win
  const status = sidecar.getStatus()
  if (status.state === 'ready' && status.apiPort) {
    const appUrl = getAppUrl(status.apiPort, pendingNavigationPath ?? workspaceState.route ?? '/overview')
    pendingNavigationPath = null
    if (appUrl) void win.loadURL(appUrl).catch(error => console.error('[vestry] renderer load failed', error))
  }
}

function openExternalSafely(url: string): void {
  if (isSafeExternalUrl(url)) void shell.openExternal(url)
}

function sidecarOrigin(): string | null {
  const port = sidecar?.preferredApiPort()
  return port ? `http://127.0.0.1:${port}` : null
}

function trustedRendererOrigins(): ReadonlySet<string> {
  const origins = new Set<string>()
  const devOrigin = originOf(getDevRendererUrl() ?? '')
  const apiOrigin = sidecarOrigin()
  if (devOrigin) origins.add(devOrigin)
  if (apiOrigin) origins.add(apiOrigin)
  return origins
}

function isTrustedAppNavigationUrl(url: string): boolean {
  // Recovery documents are not application history entries.
  return isTrustedRendererUrl(url, trustedRendererOrigins())
}

function getDevRendererUrl(): string | null {
  if (app.isPackaged) return null
  const raw = process.env.VESTRY_DESKTOP_RENDERER_URL?.trim()
  if (!raw) return null

  try {
    const url = new URL(raw)
    if (!isLoopbackHttpUrl(url.href)) return null
    return url.href
  } catch {
    return null
  }
}

function getAppUrl(apiPort: number | null, navigationPath = '/overview'): string | null {
  const devRendererUrl = getDevRendererUrl()
  const baseUrl = devRendererUrl ?? (apiPort ? `http://127.0.0.1:${apiPort}/` : null)
  if (!baseUrl) return null
  return new URL(navigationPath, baseUrl).href
}

/** One readiness check per runtime generation, shared by boot and renderer reloads. */
function waitForBackendAdmission(): Promise<SidecarStatus> {
  if (!sidecar) return Promise.reject(new Error('Backend has not been started'))
  return backendAdmission ??= sidecar.waitUntilReady().then(async status => {
    if (!status.apiPort) throw new Error('Backend reported ready without an API port')
    if (process.env.VESTRY_STARTUP_TRACE === '1') console.info('VESTRY_STARTUP_TRACE ' + JSON.stringify({ phase: 'backend_ready', main_ms: performance.now() - launchStartedAt }))
    await waitForHealth(`http://127.0.0.1:${status.apiPort}/ready`)
    return status
  }).catch(error => {
    // A renderer reload must be able to observe a backend that finished its
    // migration after the previous readiness attempt timed out.
    backendAdmission = undefined
    throw error
  })
}

// ---------------------------------------------------------------------------
// CSP for responses served by the local backend
// ---------------------------------------------------------------------------

function installCsp(): void {
  const localConnectOrigins = [...trustedRendererOrigins()]
  const cspOptions = {
    allowViteDev: getDevRendererUrl() !== null,
    localConnectOrigins,
  }
  const mainFrameCsp = buildDesktopCsp(appConfig, cspOptions)
  const subFrameCsp = buildDesktopCsp(appConfig, {
    ...cspOptions,
    documentType: 'same-origin-frame',
  })

  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    const isLocalDoc =
      (details.resourceType === 'mainFrame' || details.resourceType === 'subFrame') &&
      isTrustedRendererUrl(details.url, trustedRendererOrigins())
    if (!isLocalDoc) {
      callback({ responseHeaders: details.responseHeaders })
      return
    }
    callback({
      responseHeaders: {
        ...details.responseHeaders,
        'Content-Security-Policy': [
          details.resourceType === 'subFrame' ? subFrameCsp : mainFrameCsp,
        ],
      },
    })
  })
}

function installPermissionPolicy(): void {
  session.defaultSession.setPermissionCheckHandler(() => false)
  session.defaultSession.setPermissionRequestHandler((_webContents, _permission, callback) => {
    callback(false)
  })
}

// ---------------------------------------------------------------------------
// IPC surface (must stay in sync with preload.ts)
// ---------------------------------------------------------------------------

type TrustedIpcHandler = (event: IpcMainInvokeEvent, ...args: any[]) => unknown

function assertTrustedIpcSender(event: IpcMainInvokeEvent): void {
  const win = getLiveMainWindow()
  const senderUrl = event.senderFrame?.url
  if (
    !win ||
    event.sender !== win.webContents ||
    !senderUrl ||
    !isTrustedRendererUrl(senderUrl, trustedRendererOrigins())
  ) {
    throw new Error('IPC request rejected from an untrusted renderer')
  }
}

function registerTrustedIpcHandler(channel: string, handler: TrustedIpcHandler): void {
  ipcMain.handle(channel, (event, ...args) => {
    assertTrustedIpcSender(event)
    return handler(event, ...args)
  })
}

function registerIpc(): void {
  const messagesAccessGuide = new MessagesAccessGuide(path.join(app.isPackaged ? process.resourcesPath : path.resolve(__dirname, '../resources'), 'native', 'vestry-messages-access'), () => {
    getLiveMainWindow()?.webContents.send('messages:access-granted')
  }, () => {
    const window = getLiveMainWindow()
    window?.show()
    window?.focus()
  }, error => {
    console.error('[messages] Permission guide failed:', error)
    const window = getLiveMainWindow()
    window?.webContents.send('messages:access-error')
    window?.show()
    window?.focus()
  })
  app.once('will-quit', () => messagesAccessGuide.dispose())
  registerTrustedIpcHandler('startup:phase', (_event, phase: unknown, rendererMs: unknown) => {
    if (process.env.VESTRY_STARTUP_TRACE !== '1') return
    if (typeof phase !== 'string' || !/^[a-z_]{1,50}$/.test(phase) || typeof rendererMs !== 'number') return
    console.info('VESTRY_STARTUP_TRACE ' + JSON.stringify({ phase, renderer_ms: rendererMs, main_ms: performance.now() - launchStartedAt }))
  })
  registerTrustedIpcHandler('workspace:bootstrap', (event, successful = true) => {
    rendererBootstraps.get(event.sender.id)?.(successful === true)
  })
  registerTrustedIpcHandler('workspace:background', (_event, color: unknown) => {
    if (typeof color !== 'string' || !/^#[\da-f]{6}$/i.test(color)) return
    workspaceState.backgroundColor = color
    getLiveMainWindow()?.setBackgroundColor(color)
    scheduleWorkspaceSave()
  })
  registerTrustedIpcHandler('appearance:set-theme', (_event, theme: unknown) => {
    if (theme !== 'light' && theme !== 'dark' && theme !== 'system') {
      throw new Error('Invalid appearance preference')
    }
    nativeTheme.themeSource = theme
  })
  nativeTheme.on('updated', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.setBackgroundColor(workspaceState.backgroundColor ?? (nativeTheme.shouldUseDarkColors ? '#141414' : '#fcfcfc'))
    }
  })
  registerTrustedIpcHandler('messages:open-privacy-settings', () => messagesAccessGuide.open())
  registerTrustedIpcHandler('messages:open-contacts-settings', async () => {
    if (process.platform !== 'darwin') throw new Error('Messages requires macOS.')
    await shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_Contacts')
  })
  registerTrustedIpcHandler('backend:status', () => {
    const status = sidecar?.getStatus()
    return status?.state === 'failed' ? { ...status, failureReportingOwned: backendFailureOwned } : status ?? null
  })
  registerTrustedIpcHandler('backend:wait-ready', () => waitForBackendAdmission().then(() => undefined))
  registerTrustedIpcHandler('data-backup:status:get', () => desktopBackupStatus)
  registerTrustedIpcHandler('data-backup:status:ack', (_event, operationId: unknown) => {
    if (desktopBackupStatus.phase !== 'idle' && desktopBackupStatus.phase !== 'running' &&
      desktopBackupStatus.operationId === operationId) {
      desktopBackupStatus = { phase: 'idle', sequence: desktopBackupStatus.sequence + 1 }
    }
  })

  registerTrustedIpcHandler('data-backup:export', async (_event, rawPassphrase: unknown) => {
    assertRuntimeAvailable()
    const operationId = randomBytes(16).toString('hex')
    let filename: string | undefined
    let currentStage: DesktopBackupStage = 'choosing-file'
    const progress = (stage: DesktopBackupStage) => {
      currentStage = stage
      publishBackupStatus({ phase: 'running', mode: 'export', operationId, stage, filename })
    }
    try {
      const passphrase = validateBackupPassphrase(rawPassphrase)
      const win = getLiveMainWindow()
      if (!win || !sidecar) throw new Error('Vestry is not ready to create a backup')
      progress('choosing-file')
      const date = new Date().toISOString().slice(0, 10)
      const result = await dialog.showSaveDialog(win, {
        title: 'Export encrypted Vestry backup',
        defaultPath: path.join(app.getPath('documents'), `Vestry-backup-${date}.vestrybackup`),
        filters: [{ name: 'Vestry encrypted backup', extensions: ['vestrybackup'] }],
        properties: ['createDirectory', 'showOverwriteConfirmation'],
      })
      if (result.canceled || !result.filePath) {
        publishBackupStatus({ phase: 'cancelled', mode: 'export', operationId, stage: 'choosing-file' })
        return { status: 'cancelled' as const }
      }
      const destination = result.filePath.endsWith('.vestrybackup')
        ? result.filePath
        : `${result.filePath}.vestrybackup`
      filename = path.basename(destination)
      if (runtimeIsStopping()) throw new Error('Vestry is shutting down')
      progress('snapshot')
      await sidecar.exportEncryptedBackup(destination, passphrase, app.getVersion(), progress)
      publishBackupStatus({ phase: 'completed', mode: 'export', operationId, stage: 'verifying', filename })
      return { status: 'saved' as const, filename }
    } catch (error) {
      publishBackupStatus({ phase: 'failed', mode: 'export', operationId, stage: currentStage, filename,
        error: error instanceof Error ? error.message : 'Please try again.' })
      return { status: 'failed' as const }
    }
  })

  registerTrustedIpcHandler('data-backup:restore', async (_event, rawPassphrase: unknown) => {
    assertRuntimeAvailable()
    const operationId = randomBytes(16).toString('hex')
    let filename: string | undefined
    let currentStage: DesktopBackupStage = 'choosing-file'
    const progress = (stage: DesktopBackupStage) => {
      currentStage = stage
      publishBackupStatus({ phase: 'running', mode: 'restore', operationId, stage, filename })
    }
    try {
      const passphrase = validateBackupPassphrase(rawPassphrase)
      const win = getLiveMainWindow()
      if (!win || !sidecar) throw new Error('Vestry is not ready to restore a backup')
      progress('choosing-file')
      const selection = await dialog.showOpenDialog(win, {
        title: 'Restore encrypted Vestry backup',
        filters: [{ name: 'Vestry encrypted backup', extensions: ['vestrybackup'] }],
        properties: ['openFile'],
      })
      const source = selection.filePaths[0]
      if (selection.canceled || !source) {
        publishBackupStatus({ phase: 'cancelled', mode: 'restore', operationId, stage: 'choosing-file' })
        return { status: 'cancelled' as const }
      }

      filename = path.basename(source)
      progress('verifying')
      await sidecar.verifyEncryptedBackup(source, passphrase, app.getVersion())
      progress('confirming')
      const confirmation = await dialog.showMessageBox(win, {
        type: 'warning',
        title: 'Restore Vestry backup?',
        message: 'Restore this encrypted backup?',
        detail:
          'Your current local database will be replaced. Vestry creates a verified safety snapshot before making changes and restores it automatically if the import fails.',
        buttons: ['Cancel', 'Restore backup'],
        defaultId: 0,
        cancelId: 0,
        noLink: true,
      })
      if (confirmation.response !== 1) {
        publishBackupStatus({ phase: 'cancelled', mode: 'restore', operationId, stage: 'confirming', filename })
        return { status: 'cancelled' as const }
      }

      if (runtimeIsStopping()) throw new Error('Vestry is shutting down')
      await sidecar.restoreEncryptedBackup(source, passphrase, app.getVersion(), sidecarEnvironment(), progress)
      const status = sidecar.getStatus()
      const appUrl = getAppUrl(status.apiPort)
      const liveWin = getLiveMainWindow()
      if (appUrl && liveWin) {
        progress('reloading')
        await liveWin.loadURL(appUrl)
      }
      publishBackupStatus({ phase: 'completed', mode: 'restore', operationId, stage: 'reloading', filename })
      return { status: 'restored' as const, filename }
    } catch (error) {
      publishBackupStatus({ phase: 'failed', mode: 'restore', operationId, stage: currentStage, filename,
        error: error instanceof Error ? error.message : 'Please try again.' })
      return { status: 'failed' as const }
    }
  })

  registerTrustedIpcHandler(DESKTOP_NAVIGATION_CHANNELS.getState, (event) =>
    getDesktopNavigationState(event.sender.navigationHistory, isTrustedAppNavigationUrl)
  )
  registerTrustedIpcHandler(DESKTOP_NAVIGATION_CHANNELS.goBack, (event) => {
    goBackWithinApp(event.sender.navigationHistory, isTrustedAppNavigationUrl)
  })
  registerTrustedIpcHandler(DESKTOP_NAVIGATION_CHANNELS.goForward, (event) => {
    goForwardWithinApp(event.sender.navigationHistory, isTrustedAppNavigationUrl)
  })

  registerTrustedIpcHandler('license:status', () => currentStatus(appConfig))
  registerTrustedIpcHandler('license:validate', (_event, accessToken: unknown) =>
    validateOnline(appConfig, typeof accessToken === 'string' ? accessToken : null)
  )

  registerTrustedIpcHandler('app:info', () => ({
    version: app.getVersion(),
    platform: process.platform,
    architecture: process.arch,
    packaged: app.isPackaged,
    privacy: {
      supabaseRegion: appConfig.privacy?.supabaseRegion ?? 'See published Privacy Notice',
      supabaseRetention: appConfig.privacy?.supabaseRetention ?? 'See published Privacy Notice',
      sentryRetention: appConfig.privacy?.sentryRetention ?? 'See published Privacy Notice',
      privacyNoticeUrl: appConfig.privacy?.privacyNoticeUrl ?? null,
      privacyRequestUrl: appConfig.privacy?.privacyRequestUrl ?? null,
    },
  }))
  registerTrustedIpcHandler('performance:snapshot', () => ({
    sampledAt: Date.now(),
    processes: app.getAppMetrics().map((metric) => ({
      pid: metric.pid,
      type: metric.type,
      cpuPercent: metric.cpu.percentCPUUsage,
      workingSetSizeKb: metric.memory.workingSetSize,
      peakWorkingSetSizeKb: metric.memory.peakWorkingSetSize,
      privateBytesKb: metric.memory.privateBytes,
    })),
  }))

  registerTrustedIpcHandler('telemetry:user:set', (_event, user: unknown) => {
    const identity = parseDiagnosticUser(user)
    const scope = Sentry?.getIsolationScope()
    if (scope && scope.getUser()?.id !== identity?.id) {
      scope.clearBreadcrumbs()
      scope.setLastEventId(undefined)
    }
    Sentry?.setUser(identity)
  })
  registerTrustedIpcHandler('telemetry:preferences:get', () => readTelemetryPreferences())
  registerTrustedIpcHandler('telemetry:preferences:set', async (_event, value: unknown) => {
    if (
      typeof value !== 'object' ||
      value === null ||
      !('productAnalytics' in value) ||
      typeof value.productAnalytics !== 'boolean' ||
      !('crashReports' in value) ||
      typeof value.crashReports !== 'boolean' ||
      !('consentGranted' in value) ||
      typeof value.consentGranted !== 'boolean'
    ) {
      throw new Error('Invalid telemetry preferences')
    }
    const nextPreferences = normalizeTelemetryPreferences({
      productAnalytics: value.productAnalytics,
      crashReports: value.crashReports,
      consentGranted: value.consentGranted,
    })
    writeTelemetryPreferences(nextPreferences)
    if (!nextPreferences.crashReports) await desktopDelivery?.revoke()
  })

  registerTrustedIpcHandler('menu-bar:preferences:get', () => currentMenuBarPreferences())
  registerTrustedIpcHandler('menu-bar:preferences:set', (_event, value: unknown) => {
    if (
      typeof value !== 'object' ||
      value === null ||
      !('enabled' in value) ||
      typeof value.enabled !== 'boolean'
    ) {
      throw new Error('Invalid menu bar preferences')
    }
    return setMenuBarEnabled(value.enabled)
  })
  registerTrustedIpcHandler('menu-bar:snapshot:update', (_event, value: unknown) => {
    menuBarSnapshot = normalizeMenuBarSnapshot(value)
  })
  registerTrustedIpcHandler('update:status:get', () => desktopUpdateStatus)
  registerTrustedIpcHandler('update:preferences:get', async () => {
    // A settings snapshot must not freeze a transient startup state as
    // unsupported. Share the deferred initialization with bootstrap.
    await startUpdaterAfterBootstrap()
    return {
      ...currentUpdatePreferences(), supported: updaterController !== null,
      ...(!updaterController ? {
        unavailableReason: !app.isPackaged ? 'development' as const
          : !appConfig.updates?.enabled ? 'disabled' as const : 'initialization-failed' as const,
      } : {}),
    }
  })
  registerTrustedIpcHandler('update:preferences:set', (_event, value: unknown) => {
    const next = parseUpdatePreferences(value)
    if (!updaterController) throw new Error('Updates are not available in this installation.')
    updaterController.setPreferences(next)
    return { ...currentUpdatePreferences(), supported: true }
  })
  registerTrustedIpcHandler('update:check', checkForApplicationUpdates)
  registerTrustedIpcHandler('update:install', () => updaterController?.install())

  registerTrustedIpcHandler('session-context-menu:show', (event, options: unknown) => {
    const window = BrowserWindow.fromWebContents(event.sender)
    if (!window || window.isDestroyed()) return null

    const canModify =
      typeof options === 'object' &&
      options !== null &&
      'canModify' in options &&
      options.canModify === true
    const isPinned =
      typeof options === 'object' &&
      options !== null &&
      'isPinned' in options &&
      options.isPinned === true

    type SessionMenuAction = 'open' | 'rename' | 'pin' | 'unpin' | 'archive' | 'delete'

    return new Promise<SessionMenuAction | null>((resolve) => {
      let resolved = false
      const finish = (action: SessionMenuAction | null) => {
        if (resolved) return
        resolved = true
        resolve(action)
      }

      const menu = Menu.buildFromTemplate([
        { label: 'Open chat', click: () => finish('open') },
        { label: 'Rename', enabled: canModify, click: () => finish('rename') },
        { type: 'separator' },
        {
          label: isPinned ? 'Unpin' : 'Pin',
          enabled: canModify,
          click: () => finish(isPinned ? 'unpin' : 'pin'),
        },
        { label: 'Archive', enabled: canModify, click: () => finish('archive') },
        { type: 'separator' },
        { label: 'Delete', enabled: canModify, click: () => finish('delete') },
      ])
      menu.popup({ window, callback: () => finish(null) })
    })
  })
}

function sidecarEnvironment(): Record<string, string | undefined> {
  const devOrigin = originOf(getDevRendererUrl() ?? '')
  return {
    VESTRY_CHATGPT_CREDENTIAL_KEY: chatgptWrappingKey,
    VESTRY_CREDENTIAL_KEY: applicationWrappingKey,
    VESTRY_GMAIL_OAUTH_CLIENT_ID: appConfig.gmail?.clientId ?? process.env.VESTRY_GMAIL_OAUTH_CLIENT_ID,
    VESTRY_GMAIL_OAUTH_CLIENT_SECRET: appConfig.gmail?.clientSecret ?? process.env.VESTRY_GMAIL_OAUTH_CLIENT_SECRET,
    VESTRY_DESKTOP_BUILD_ID: app.isPackaged ? app.getVersion() : 'dev',
    VESTRY_DESKTOP_LIFECYCLE: app.isPackaged ? '1' : undefined,
    VESTRY_DESKTOP_DEV: app.isPackaged ? undefined : process.env.VESTRY_DESKTOP_DEV ?? '1',
    VESTRY_RUNTIME_MODE: 'local_app',
    VESTRY_INFERENCE_MODE: 'managed',
    VESTRY_INFERENCE_GATEWAY_URL: appConfig.inference?.gatewayUrl ?? process.env.VESTRY_INFERENCE_GATEWAY_URL,
    VESTRY_PROMPT_SOURCE: appConfig.prompts?.bundleUrl ? 'proxy' : process.env.VESTRY_PROMPT_SOURCE,
    VESTRY_PROMPT_BUNDLE_URL: appConfig.prompts?.bundleUrl ?? process.env.VESTRY_PROMPT_BUNDLE_URL,
    VESTRY_PROMPT_LABEL: appConfig.prompts?.label ?? 'production',
    // The packaged backend has no .env files; without this the sidecar cannot
    // verify Supabase access tokens and /auth/session returns 503.
    SUPABASE_URL: appConfig.supabaseUrl,
    VESTRY_TELEMETRY_PREFERENCES_FILE: telemetryPreferencesFile(),
    SENTRY_DSN: appConfig.sentry?.enabled ? appConfig.sentry.sidecarDsn : undefined,
    SENTRY_ENVIRONMENT: appConfig.sentry?.environment ?? 'beta',
    SENTRY_RELEASE: `com.vestry.desktop@${app.getVersion()}`,
    CORS_ALLOWED_ORIGINS: encodeCorsAllowedOrigins([devOrigin ?? sidecarOrigin()]),
    VESTRY_DESKTOP_STARTUP_TOKEN: desktopStartupToken,
  }
}

async function installDesktopStartupCookies(apiPort: number): Promise<void> {
  await Promise.all(
    desktopStartupCookieOrigins(apiPort, getDevRendererUrl()).map((origin) =>
      session.defaultSession.cookies.set({
        url: `${origin}/`,
        name: DESKTOP_STARTUP_COOKIE,
        value: desktopStartupToken,
        httpOnly: true,
        secure: false,
        sameSite: 'strict',
        path: '/',
      })
    )
  )
}

function openFeedback(): void {
  const win = getLiveMainWindow()
  if (win) {
    win.webContents.send('feedback:open')
    win.show()
    win.focus()
  }
}

function buildMenuBarMenu(): Menu {
  const template: Electron.MenuItemConstructorOptions[] = [{ label: 'Recent', enabled: false }]

  if (menuBarSnapshot.recentChats === null) {
    template.push({
      label: 'Open Vestry to load recent chats',
      click: () => focusOrCreateMainWindow('/chat'),
    })
  } else if (menuBarSnapshot.recentChats.length === 0) {
    template.push({ label: 'No recent chats yet', enabled: false })
  } else {
    const visibleChats = menuBarSnapshot.recentChats.slice(0, 3)
    const overflowChats = menuBarSnapshot.recentChats.slice(3)
    template.push(
      ...visibleChats.map((chat) => ({
        label: formatRecentChatLabel(chat.title),
        click: () => focusOrCreateMainWindow(`/chat?session=${encodeURIComponent(chat.sessionId)}`),
      }))
    )
    template.push({
      label: 'More',
      submenu: [
        ...overflowChats.map((chat) => ({
          label: formatRecentChatLabel(chat.title),
          click: () =>
            focusOrCreateMainWindow(`/chat?session=${encodeURIComponent(chat.sessionId)}`),
        })),
        ...(overflowChats.length > 0 ? [{ type: 'separator' as const }] : []),
        { label: 'All chats', click: () => focusOrCreateMainWindow('/chat') },
      ],
    })
  }

  template.push({ type: 'separator' }, { label: 'Budget', enabled: false })

  if (menuBarSnapshot.budget?.availability === 'available') {
    template.push({
      label: formatBudgetUsageHeadline(menuBarSnapshot.budget),
      click: () => focusOrCreateMainWindow('/budgeting'),
    })
  } else if (menuBarSnapshot.budget?.availability === 'unavailable') {
    template.push({
      label: 'No monthly budget',
      click: () => focusOrCreateMainWindow('/budgeting'),
    })
  } else {
    template.push({
      label: 'Open Vestry to load usage',
      click: () => focusOrCreateMainWindow('/budgeting'),
    })
  }

  template.push({ type: 'separator' }, { label: 'Transactions', enabled: false })

  if (menuBarSnapshot.recentTransactions === null) {
    template.push({
      label: 'Open Vestry to load transactions',
      click: () => focusOrCreateMainWindow('/transactions'),
    })
  } else if (menuBarSnapshot.recentTransactions.length === 0) {
    template.push({ label: 'No recent transactions yet', enabled: false })
  } else {
    template.push(
      ...menuBarSnapshot.recentTransactions.map((transaction) => ({
        label: formatRecentTransactionLabel(transaction),
        sublabel: transaction.accountName,
        click: () => focusOrCreateMainWindow('/transactions'),
      }))
    )
  }

  template.push(
    { type: 'separator' },
    {
      label: 'New chat',
      accelerator: 'CommandOrControl+N',
      click: () => focusOrCreateMainWindow('/chat?new=1'),
    },
    { label: 'Open Vestry', click: () => focusOrCreateMainWindow() },
    { type: 'separator' },
    { label: 'Overview', click: () => focusOrCreateMainWindow('/overview') },
    { type: 'separator' },
    {
      label: 'Settings…',
      accelerator: 'CommandOrControl+,',
      click: () => focusOrCreateMainWindow('/settings/profile'),
    },
    { type: 'separator' },
    {
      label: 'Quit Vestry',
      accelerator: 'CommandOrControl+Q',
      click: () => app.quit(),
    }
  )

  return Menu.buildFromTemplate(template)
}

function resolveMenuBarIconPath(): string {
  if (app.isPackaged) {
    return path.join(process.resourcesPath, 'menubar', 'vestry-menubar.png')
  }
  return path.join(repoRoot(), 'desktop', 'assets', 'vestry-menubar.png')
}

function createMenuBarTray(): Tray {
  const icon = nativeImage.createFromPath(resolveMenuBarIconPath())
  if (icon.isEmpty()) {
    throw new Error('Vestry menu bar icon could not be loaded')
  }
  const iconSize = icon.getSize()
  if (iconSize.width >= iconSize.height) {
    throw new Error('Vestry menu bar icon must preserve the portrait logo ratio')
  }

  const tray = new Tray(icon)
  tray.setToolTip('Vestry')
  const openMenu = () => tray.popUpContextMenu(buildMenuBarMenu())
  tray.on('click', openMenu)
  tray.on('right-click', openMenu)
  return tray
}

function currentMenuBarPreferences(): {
  supported: boolean
  enabled: boolean
} {
  const supported = process.platform === 'darwin'
  return {
    supported,
    enabled: supported && menuBarTray !== null && !menuBarTray.isDestroyed(),
  }
}

function setMenuBarEnabled(
  enabled: boolean,
  options: { persist?: boolean; refreshApplicationMenu?: boolean } = {}
): { supported: boolean; enabled: boolean } {
  if (process.platform !== 'darwin') {
    return currentMenuBarPreferences()
  }

  if (enabled && (!menuBarTray || menuBarTray.isDestroyed())) {
    menuBarTray = createMenuBarTray()
  } else if (!enabled && menuBarTray) {
    menuBarTray.destroy()
    menuBarTray = null
  }

  if (options.persist !== false) {
    writeDesktopPreferences({ menuBarEnabled: enabled })
  }
  if (options.refreshApplicationMenu !== false) {
    installApplicationMenu()
  }
  return currentMenuBarPreferences()
}

function installApplicationMenu(): void {
  const template: Electron.MenuItemConstructorOptions[] = [
    ...(process.platform === 'darwin'
      ? [
          {
            label: app.name,
            submenu: [
              { role: 'about' as const },
              { type: 'separator' as const },
              ...(app.isPackaged && appConfig.updates?.enabled
                ? [
                    {
                      label: 'Check for Updates…',
                      enabled: !runtimeIsStopping() && updaterStartup === null &&
                        !['draining', 'handing-off'].includes(desktopUpdateStatus.phase),
                      click: () => {
                        void checkForApplicationUpdates().catch(() => {
                          void dialog.showMessageBox({ type: 'error', title: 'Vestry updates',
                            message: 'The update service could not start. Please try Check for Updates again.',
                            buttons: ['OK'] })
                        })
                      },
                    },
                    { type: 'separator' as const },
                  ]
                : []),
              {
                label: 'Show in menu bar',
                type: 'checkbox' as const,
                checked: currentMenuBarPreferences().enabled,
                click: (item: Electron.MenuItem) => {
                  setMenuBarEnabled(item.checked)
                },
              },
              { type: 'separator' as const },
              { role: 'quit' as const },
            ],
          },
        ]
      : []),
    { role: 'editMenu' },
    { role: 'viewMenu' },
    { role: 'windowMenu' },
    {
      role: 'help',
      submenu: [{ label: 'Report a problem…', click: openFeedback }],
    },
  ]
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------

// Clear only renderer caches on the volume that owns them. The session
// retains cookies, local storage, IndexedDB and offline user data.
function maintainRendererCache(): void {
  const check = async () => {
    const store = session.defaultSession
    const volume = await fs.promises.statfs(app.getPath('sessionData'))
    if (volume.bavail * volume.bsize < 4 * 1024 ** 3 && await store.getCacheSize() > 0) {
      await store.clearCache()
      await store.clearCodeCaches({})
    }
  }
  let stopped = false
  let timer: NodeJS.Timeout | undefined
  const maintain = async () => {
    try { await check() } catch (error) { console.warn('Renderer cache maintenance failed', error) }
    if (!stopped) timer = setTimeout(maintain, 60_000).unref()
  }
  app.once('will-quit', () => {
    stopped = true
    clearTimeout(timer)
  })
  void maintain()
}

async function boot(): Promise<void> {
  // Dev runs get their own data home so experiments never touch real data.
  const isolatedDataHome = process.env.CI === 'true' ? headlessCiDataHome : undefined
  const dataHome = isolatedDataHome
    ? path.resolve(isolatedDataHome)
    : path.join(app.getPath('appData'), app.isPackaged ? 'Vestry' : 'Vestry-Dev')
  maintainRendererCache()
  desktopStartupToken = ensureDesktopStartupToken(dataHome)
  chatgptWrappingKey = chatGPTCredentialKey(dataHome)
  applicationWrappingKey = applicationCredentialKey(dataHome)
  const backendLogFile = path.join(app.getPath('logs'), 'vestry-backend.log')
  const preferredApiPort = app.isPackaged
    ? await resolvePackagedApiPort(dataHome, backendLogFile)
    : undefined
  let previousBackendState = 'stopped'
  sidecar = new SidecarManager(
    { ...runtimePaths },
    dataHome,
    {
      onStateChange: (status, failureReported) => {
        if (status.state !== previousBackendState && status.state !== 'ready') backendAdmission = undefined
        if (process.env.VESTRY_STARTUP_TRACE === '1' && status.state === 'starting' && status.pid) console.info('VESTRY_STARTUP_TRACE ' + JSON.stringify({ phase: 'backend_process_started', pid: status.pid, main_ms: performance.now() - launchStartedAt }))
        if (status.state !== 'failed') backendFailureOwned = false
        else if (previousBackendState !== 'failed' && !runtimeIsStopping()) {
          backendFailureOwned = failureReported
          if (!failureReported && Sentry && readTelemetryPreferences().crashReports) {
            captureSidecarFailure(new Error(status.lastError ?? 'Backend failed'), 'desktop_backend', previousBackendState)
            backendFailureOwned = true
          }
        }
        if (status.state === 'ready' && previousBackendState !== 'ready') desktopSentryPolicy?.recovered('backend_failed')
        previousBackendState = status.state
        const win = getLiveMainWindow()
        if (win) {
          win.webContents.send('backend:event', status)
        }
      },
      onLog: (line) => {
        if (process.env.VESTRY_STARTUP_TRACE !== '1') return
        const stage = /^VESTRY_DESKTOP_STAGE stage=(\w+) elapsed_ms=(\d+)$/.exec(line)
        if (stage) console.info('VESTRY_STARTUP_TRACE ' + JSON.stringify({ phase: `backend_${stage[1]}`, python_ms: Number(stage[2]), main_ms: performance.now() - launchStartedAt }))
      },
    },
    backendLogFile,
    preferredApiPort,
    !app.isPackaged,
    process.platform === 'win32' ? undefined : path.join(dataHome, 'backend.sock')
  )

  const startup = new AbortController()
  runtimeLifecycle = new RuntimeLifecycle({
    check: () => {
      if (sidecar!.isDataOperationActive()) throw new Error('A data operation is still running. Wait for it to finish before quitting.')
    },
    stop: remainingMs => {
      startup.abort()
      return sidecar!.stopGracefully(remainingMs)
    },
    forceStop: () => sidecar!.stop(3000),
  })
  if (app.isPackaged) unbindQuitLifecycle = bindQuitLifecycle(app, runtimeLifecycle, async error => {
    Sentry?.captureException(error, { tags: { stage: 'desktop_shutdown' } })
    if (sidecar!.isDataOperationActive()) {
      const { response } = await dialog.showMessageBox({ type: 'info', message: 'A data operation is still running.',
        detail: 'Wait for backup or restore to finish before quitting Vestry.',
        buttons: ['Retry', 'Cancel'], defaultId: 1, cancelId: 1 })
      if (response === 0) setImmediate(() => app.quit())
      return
    }
    const { response } = await dialog.showMessageBox({ type: 'error', message: 'Vestry could not finish quitting safely.',
      detail: `${String(error)}\n\nRetry waits for an orderly shutdown. Quit Anyway interrupts unfinished work.`,
      buttons: ['Retry', 'Quit Anyway', 'Cancel'], defaultId: 0, cancelId: 2 })
    if (response === 0) setImmediate(() => app.quit())
    else if (response === 1) {
      // Explicit emergency escape: reap only our runtime, then bypass window
      // vetoes. Never use this path for an automatic update installation.
      try {
        await runtimeLifecycle!.forceStop()
        app.exit(1)
      } catch (forceError) {
        Sentry?.captureException(forceError, { tags: { stage: 'desktop_shutdown_forced' } })
        await dialog.showMessageBox({ type: 'error', message: 'Vestry could not stop its local services.',
          detail: `${String(forceError)}\n\nWait for any data operation to finish, then retry Quit.`, buttons: ['OK'] })
      }
    }
  })

  if (process.env.VESTRY_STARTUP_TRACE === '1') console.info('VESTRY_STARTUP_TRACE ' + JSON.stringify({ phase: 'backend_begin', main_ms: performance.now() - launchStartedAt }))
  await sidecar.ensureReady(sidecarEnvironment(), startup.signal)
  startup.signal.throwIfAborted()
  if (process.platform !== 'win32') rendererServer = await startRendererServer({
    port: sidecar.preferredApiPort(), socketPath: path.join(dataHome, 'backend.sock'),
    staticRoot: runtimePaths.staticDir, startupToken: desktopStartupToken,
    reportUnavailable: error => {
      if (!Sentry || !readTelemetryPreferences().crashReports || sidecar?.getStatus().state !== 'ready' || runtimeIsStopping()) return
      captureSidecarFailure(error, 'desktop_backend_proxy')
    },
    onAvailable: () => desktopSentryPolicy?.recovered('desktop_backend_proxy'),
  })
  startup.signal.throwIfAborted()
  if (process.env.VESTRY_STARTUP_TRACE === '1') {
    const starts = new Map<number, number>()
    session.defaultSession.webRequest.onBeforeRequest((details, callback) => {
      starts.set(details.id, performance.now())
      callback({})
    })
    session.defaultSession.webRequest.onCompleted(details => {
      const start = starts.get(details.id)
      starts.delete(details.id)
      if (start === undefined) return
      const duration = performance.now() - start
      if (details.resourceType !== 'xhr' && details.resourceType !== 'mainFrame' && duration < 200) return
      const url = new URL(details.url)
      console.info('VESTRY_STARTUP_TRACE ' + JSON.stringify({ phase: 'request', path: url.pathname, type: details.resourceType, status: details.statusCode, duration_ms: duration, main_ms: performance.now() - launchStartedAt }))
    })
    session.defaultSession.webRequest.onErrorOccurred(details => {
      starts.delete(details.id)
      console.info('VESTRY_STARTUP_TRACE ' + JSON.stringify({ phase: 'request_error', path: new URL(details.url).pathname, error: details.error }))
    })
  }
  installCsp()
  installPermissionPolicy()
  registerIpc()
  setMenuBarEnabled(readDesktopPreferences().menuBarEnabled, {
    persist: false,
    refreshApplicationMenu: false,
  })
  installApplicationMenu()

  workspaceState = readWorkspaceState(path.join(app.getPath('userData'), 'workspace-state.json'))
  mainWindow = createWindow()


  const admitted = waitForBackendAdmission()
  const loadRenderer = async () => {
    const apiPort = sidecar!.preferredApiPort()
    const appUrl = getAppUrl(apiPort, pendingNavigationPath ?? workspaceState.route ?? '/overview')
    pendingNavigationPath = null
    if (!appUrl) throw new Error('No renderer URL is available')
    const devRendererOrigin = originOf(getDevRendererUrl() ?? '')
    if (devRendererOrigin && (!rendererServer || new URL(devRendererOrigin).port !== String(apiPort))) await waitForHealth(`${devRendererOrigin}/`)
    await installDesktopStartupCookies(apiPort)
    const win = getLiveMainWindow()
    if (win) await win.loadURL(appUrl).catch(error => console.error('[vestry] renderer load failed; recovery page owns retry', error))
  }
  // Parse frontend modules while the backend prepares. The renderer's trusted
  // readiness call still gates the business tree on the complete HTTP check.
  await Promise.all([admitted, rendererServer || getDevRendererUrl() ? loadRenderer() : admitted.then(loadRenderer)])
  desktopSentryPolicy?.recovered('desktop_boot')
  const updateLog = path.join(app.getPath('logs'), 'vestry-updates.log')
  if (app.isPackaged && confirmUpdateBoot(`${updateLog}.pending`, app.getVersion())) {
    try {
      fs.appendFileSync(updateLog, `${JSON.stringify({ at: new Date().toISOString(), event: 'installed-and-healthy', version: app.getVersion() })}\n`, { mode: 0o600 })
    } catch { /* Diagnostics cannot block a healthy boot. */ }
  }

}

function captureSidecarFailure(error: unknown, stage: string, previousState?: string): void {
  Sentry?.captureException(error, {
    captureContext: {
      tags: { stage, error_code: stage === 'desktop_backend' ? 'backend_failed' : stage },
      contexts: { backend: { state: sidecar?.getStatus().state, previous_state: previousState } },
    },
  })
}

function handleDesktopBootFailure(error: unknown): void {
  // Quit owns the child even if its pending READY or renderer load now rejects.
  if (runtimeIsStopping()) return
  const message = error instanceof Error ? error.message : String(error)
  // A failed transition has already been reported by its state owner.
  if (sidecar?.getStatus().state !== 'failed') captureSidecarFailure(error, 'desktop_boot')
  console.error(`[vestry] desktop boot failed: ${message}`)
  // showErrorBox is a synchronous native modal; on a headless CI runner
  // nobody can dismiss it and the process hangs until the job times out.
  if (!process.env.CI) {
    dialog.showErrorBox(
      'Vestry failed to start',
      `${message}\n\nLog file: ${path.join(app.getPath('logs'), 'vestry-backend.log')}`
    )
  }
  clearTimeout(updaterStartupRetry)
  updaterController?.dispose()
  unbindQuitLifecycle?.()
  unbindQuitLifecycle = undefined
  // Startup failure has no admitted user work. Reap only this launcher's owned
  // runtime, then bypass the interactive drain which requires a healthy backend.
  void (sidecar?.stop() ?? Promise.resolve()).catch(error => {
    Sentry?.captureException(error, { tags: { stage: 'desktop_boot_cleanup' } })
  }).finally(() => { app.quit() })
}


app.whenReady().then(() => boot().catch(handleDesktopBootFailure))

app.on('activate', () => {
  focusOrCreateMainWindow()
})

app.on('window-all-closed', () => {
  // macOS convention: keep the app (and local services) alive in the Dock.
  if (process.platform !== 'darwin') app.quit()
})

app.on('quit', () => {
  clearTimeout(updaterStartupRetry)
  updaterController?.dispose()
  void rendererServer?.close()
})
