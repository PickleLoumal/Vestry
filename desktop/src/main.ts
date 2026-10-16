import { installRendererRecovery } from './renderer-recovery'
import { randomBytes } from 'node:crypto'
import type { DesktopBackupStatus, DesktopBackupStage } from '../../packages/runtime-contracts/src/desktop-backup'
import { BusinessUpdates } from './business-updates'
import * as fs from 'node:fs'
import * as path from 'node:path'
import * as tls from 'node:tls'
import { autoUpdater } from 'electron-updater'
import * as Sentry from '@sentry/electron/main'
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
  session,
  shell,
} from 'electron'
import { enrichSentryEvent, parseDiagnosticUser } from '../../packages/telemetry/sentry'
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
import {
  desktopStartupCookieOrigins,
  encodeCorsAllowedOrigins,
  isLoopbackHttpUrl,
  isSafeExternalUrl,
  isTrustedRendererUrl,
  originOf,
} from './security'
import { SidecarManager, readSidecarLog, resolvePackagedApiPort } from './sidecar'
import type { DesktopUpdateState, DesktopUpdateStatus } from './update-status'
import { setupAutoUpdater } from './updater'
import { ChannelGitHubProvider } from './github-update-provider'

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
// Signed update E2E uses an isolated home and a local HTTPS fixture. It cannot
// override the trust root embedded in the app, or run against the user's home.
const updateE2EFile = isHeadlessCi && headlessCiDataHome
  ? path.join(path.resolve(headlessCiDataHome), 'update-test.json') : null
const updateE2E = updateE2EFile && process.env.VESTRY_DESKTOP_UPDATE_E2E === '1'
  ? JSON.parse(fs.readFileSync(updateE2EFile, 'utf8')) as {
    repositoryUrl: string; caFile: string; appRepositoryUrl?: string; visible?: boolean
  } : null
if (updateE2E) {
  if (path.dirname(path.resolve(updateE2E.caFile)) !== path.resolve(headlessCiDataHome!)) throw new Error('E2E CA must be inside its isolated home')
  tls.setDefaultCACertificates([...tls.getCACertificates('default'), fs.readFileSync(updateE2E.caFile, 'utf8')])
  if (appConfig.businessUpdates) appConfig.businessUpdates.repositoryUrl = updateE2E.repositoryUrl
  if (updateE2E.appRepositoryUrl) {
    if (!isLoopbackHttpUrl(updateE2E.appRepositoryUrl)) throw new Error('Full-update E2E feed must be on loopback')
    autoUpdater.setFeedURL({ provider: 'generic', url: updateE2E.appRepositoryUrl })
  }
}
let desktopStartupToken = ''
let businessUpdates: BusinessUpdates | null = null
let businessSourceSha: string | null = null
let businessBundleId: string | null = null
let businessUpdateInProgress = false
let desktopDataOperation = false

function assertRuntimeAvailable(): void {
  if (businessUpdateInProgress || desktopDataOperation || sidecar?.isRestarting()) throw new Error('Vestry is completing a runtime operation. Try again shortly.')
}

function releaseBusinessAdmission(): void {
  businessUpdateInProgress = false
  if (shuttingDown || sidecar?.getStatus().state !== 'ready') return
  void fetch(`http://127.0.0.1:${sidecar.getStatus().apiPort}/_desktop/business-update/cancel`, {
    method: 'POST', headers: { 'X-Vestry-Update-Token': desktopStartupToken }, signal: AbortSignal.timeout(5000),
  }).catch(() => {})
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

let sentryInitialized = false
const DISALLOWED_SENTRY_INTEGRATIONS = new Set([
  'Dedupe',
  'EventFilters',
  'InboundFilters',
  'ChildProcess',
  'ElectronMinidump',
  'LocalVariables',
  'MainProcessSession',
  'PreloadInjection',
  'RendererEventLoopBlock',
  'Screenshots',
  'SentryMinidump',
])

function initializeDesktopSentry(): void {
  if (sentryInitialized || !appConfig.sentry?.enabled || !appConfig.sentry.desktopDsn) {
    return
  }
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
    transport: Sentry.makeElectronOfflineTransport(),
    transportOptions: {
      shouldSend: () => readTelemetryPreferences().crashReports,
      shouldStore: () => readTelemetryPreferences().crashReports,
    },
    integrations: (integrations) =>
      integrations.filter((integration) => !DISALLOWED_SENTRY_INTEGRATIONS.has(integration.name)),
    beforeSend: (event, hint) => {
      if (!readTelemetryPreferences().crashReports) return null
      return enrichSentryEvent(
        event as unknown as Record<string, unknown>, hint
      ) as unknown as typeof event
    },
  })
  sentryInitialized = true
}

let mainWindow: BrowserWindow | null = null
let menuBarTray: Tray | null = null
let menuBarSnapshot: MenuBarSnapshot = EMPTY_MENU_BAR_SNAPSHOT
let sidecar: SidecarManager | null = null
let manualUpdateCheck: (() => void) | null = null
let shuttingDown = false
let quittingRequested = false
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
  app.on('second-instance', () => {
    focusOrCreateMainWindow()
  })
}

// @sentry/electron must initialize before the app 'ready' event fires — it
// registers a custom protocol that Electron only accepts pre-ready. Calling
// it from boot() (which runs on whenReady) throws, and that throw used to
// land before boot's try/catch: no window, no dialog, no sidecar — a silent
// zombie process that release CI could only kill by job timeout (VES-602).
initializeDesktopSentry()

// ---------------------------------------------------------------------------
// Window
// ---------------------------------------------------------------------------

const SPLASH_HTML = `data:text/html;charset=utf-8,${encodeURIComponent(`<!doctype html>
<html><head><meta charset="utf-8"><style>
  html,body{height:100%;margin:0;background:#F3F3F4;color-scheme:light dark;
    display:flex;align-items:center;justify-content:center;
    -webkit-app-region:drag;-webkit-user-select:none;user-select:none}
  @media (prefers-color-scheme:dark){html,body{background:#141414}}
  .logo{width:64px;height:auto;overflow:visible;
    filter:drop-shadow(0 2px 3px rgb(0 0 0 / 0.06))}
  .shimmer{animation:shimmer 1700ms cubic-bezier(0.4,0,0.2,1) infinite;
    transform:translateX(-125%);will-change:transform}
  @keyframes shimmer{
    0%,12%{transform:translateX(-125%)}
    76%,100%{transform:translateX(300%)}
  }
  @media (prefers-reduced-motion:reduce){.shimmer{animation:none;opacity:0}}
</style></head><body>
<svg class="logo" viewBox="0 0 348 417" role="img" aria-label="Vestry is loading">
  <defs>
    <g id="vestry-mark">
      <path d="M74.6995 116.022C76.999 117.308 84.886 119.541 88.0285 120.604C95.6417 123.18 103.877 126.004 111.399 128.616C116.355 130.338 131.789 134.782 135.379 136.939C136.547 137.641 142.523 158.623 143.391 161.4L158.701 210.797C163.113 224.37 167.394 237.987 171.541 251.645C173.326 257.527 175.174 263.39 177.085 269.232C178.095 272.352 180.512 278.812 180.748 281.847C182.297 301.727 180.432 321.862 181.152 341.802C178.005 340.792 173.746 338.98 170.6 337.717L151.125 329.765L99.967 308.8C91.7747 305.447 82.3007 301.305 74.1552 298.285C74.0167 297.762 73.9165 296.697 73.8552 296.697C73.7032 295.397 73.698 293.945 73.7007 292.632C73.7255 279.897 73.451 267.127 73.8877 254.402C73.9427 252.797 74.009 251.255 74.0155 249.648L74.011 148.894C74.0085 140.078 73.8312 125.809 74.221 116.624C74.4082 116.389 74.5675 116.188 74.6995 116.022Z"/>
      <path d="M297.87 119.167C298.065 119.773 297.668 141.853 297.675 144.683L297.613 217.5C297.785 243.179 297.74 268.86 297.473 294.54C297.453 295.753 297.39 297.222 296.983 298.362C293.445 300.13 289.153 301.522 285.403 303.08C256.75 314.98 228.103 326.857 199.287 338.362C196.389 339.52 193.536 340.962 190.59 341.9C190.29 340.897 190.318 331.155 190.316 329.503C190.234 318.705 190.352 307.907 190.672 297.115C190.794 292.982 190.79 288.222 191.157 284.142C194.975 282.035 218.223 273.707 219.526 271.622C225.297 262.387 231.241 249.708 236.262 239.782L267.958 177.314L287.673 138.97C291.16 132.218 294.578 126.084 297.87 119.167Z"/>
      <path d="M199.157 140.944C200.601 136.743 206.429 126.226 208.67 121.71L219.023 100.54C220.035 98.4515 224.727 87.916 226.153 87.093C228.556 87.45 238.952 91.2698 241.744 92.2335L277.2 104.5C280.742 105.711 289.205 108.886 292.38 109.691C291.342 112.883 287.245 119.614 285.44 123.101L269.315 154.413L242.012 207.87C237.438 217.135 232.796 226.367 228.089 235.565C226.911 237.819 216.883 257.318 216.388 257.57C215.589 255.995 215.784 254.173 215.525 252.483C215.688 249.363 215.467 243.971 215.459 240.639L215.351 212.307L215.352 183.207C215.371 176.578 215.55 168.82 215.129 162.282C215.056 161.638 214.985 160.75 214.856 160.138C212.226 156.976 200.392 143.595 199.157 140.944Z"/>
      <path d="M184.879 73.5227C188.076 73.2632 208.466 81.6902 214.005 82.6902C208.774 86.392 201.041 90.6442 195.314 94.0872L157.807 116.361C153.966 118.629 150.151 120.941 146.363 123.295C144.077 124.713 141.092 126.731 138.671 127.749C131.861 125.682 125.113 123.416 118.435 120.957C115.167 119.874 82.7585 109.012 82.5505 108.799C82.979 108.269 84.0352 107.742 84.6825 107.554C90.9587 105.728 97.1042 103.523 103.276 101.393L184.879 73.5227Z"/>
      <path d="M211.054 95.2441C211.198 95.3826 211.169 95.4719 211.236 95.7331C206.722 104.558 202.295 113.428 197.955 122.34C196.002 126.382 192.266 135.999 189.75 138.974C188.086 140.941 157.485 159.685 154.045 161.112C152.943 160.41 152.101 156.96 151.659 155.562C149.486 148.087 147.432 143.035 145.56 134.9C149.831 131.944 156.546 128.323 161.187 125.533L194.999 105.223C199.791 102.343 206.705 98.4366 211.054 95.2441Z"/>
    </g>
    <clipPath id="vestry-clip"><use href="#vestry-mark"/></clipPath>
    <linearGradient id="shimmer-gradient">
      <stop offset="0" stop-color="#fff" stop-opacity="0"/>
      <stop offset=".24" stop-color="#fff" stop-opacity=".12"/>
      <stop offset=".5" stop-color="#fff" stop-opacity=".94"/>
      <stop offset=".76" stop-color="#fff" stop-opacity=".12"/>
      <stop offset="1" stop-color="#fff" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <use href="#vestry-mark" fill="#d4d4d8"/>
  <g clip-path="url(#vestry-clip)">
    <rect class="shimmer" x="0" y="0" width="202" height="417" fill="url(#shimmer-gradient)"/>
  </g>
</svg>
</body></html>`)}`

function createWindow(): BrowserWindow {
  const win = new BrowserWindow({
    width: 1440,
    height: 900,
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
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#141414' : '#F3F3F4',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webviewTag: false,
      allowRunningInsecureContent: false,
      experimentalFeatures: false,
    },
  })

  win.once('closed', () => {
    if (mainWindow === win) mainWindow = null
  })
  if (!isHeadlessCi || updateE2E?.visible) {
    win.once('ready-to-show', () => win.show())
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
    if (!isTrustedRendererUrl(url, trustedRendererOrigins(), SPLASH_HTML)) {
      event.preventDefault()
      openExternalSafely(url)
    }
  })
  const publishNavigationState = () => {
    if (win.isDestroyed() || !isTrustedAppNavigationUrl(win.webContents.getURL())) return
    win.webContents.send(
      DESKTOP_NAVIGATION_CHANNELS.stateChanged,
      getDesktopNavigationState(win.webContents.navigationHistory, isTrustedAppNavigationUrl)
    )
  }
  win.webContents.on('did-navigate', publishNavigationState)
  win.webContents.on('did-navigate-in-page', publishNavigationState)
  installRendererRecovery(win.webContents, {
    canReload: () => !quittingRequested && !shuttingDown && !win.isDestroyed() &&
      isTrustedAppNavigationUrl(win.webContents.getURL()),
    report: (details) => {
      Sentry.captureMessage('Renderer process exited', {
        level: 'error',
        tags: { reason: details.reason, exit_code: String(details.exitCode) },
        contexts: { renderer: { url: win.webContents.getURL() }, backend: { ...sidecar?.getStatus() } },
      })
    },
  })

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
    const appUrl = getAppUrl(status.apiPort, pendingNavigationPath ?? '/quant')
    pendingNavigationPath = null
    void win.loadURL(appUrl ?? SPLASH_HTML)
  } else {
    void win.loadURL(SPLASH_HTML)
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
  // Deliberately exclude SPLASH_HTML: the user must never navigate back from
  // the app into the transient startup document.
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

function getAppUrl(apiPort: number | null, navigationPath = '/quant'): string | null {
  const devRendererUrl = getDevRendererUrl()
  const baseUrl = devRendererUrl ?? (apiPort ? `http://127.0.0.1:${apiPort}/` : null)
  if (!baseUrl) return null
  return new URL(navigationPath, baseUrl).href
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
  registerTrustedIpcHandler('appearance:set-theme', (_event, theme: unknown) => {
    if (theme !== 'light' && theme !== 'dark' && theme !== 'system') {
      throw new Error('Invalid appearance preference')
    }
    nativeTheme.themeSource = theme
  })
  nativeTheme.on('updated', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.setBackgroundColor(nativeTheme.shouldUseDarkColors ? '#141414' : '#F3F3F4')
    }
  })
  registerTrustedIpcHandler('backend:status', () => sidecar?.getStatus() ?? null)
  registerTrustedIpcHandler('data-backup:status:get', () => desktopBackupStatus)
  registerTrustedIpcHandler('data-backup:status:ack', (_event, operationId: unknown) => {
    if (desktopBackupStatus.phase !== 'idle' && desktopBackupStatus.phase !== 'running' &&
      desktopBackupStatus.operationId === operationId) {
      desktopBackupStatus = { phase: 'idle', sequence: desktopBackupStatus.sequence + 1 }
    }
  })

  registerTrustedIpcHandler('data-backup:export', async (_event, rawPassphrase: unknown) => {
    assertRuntimeAvailable()
    desktopDataOperation = true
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
      progress('snapshot')
      await sidecar.exportEncryptedBackup(destination, passphrase, app.getVersion(), progress)
      publishBackupStatus({ phase: 'completed', mode: 'export', operationId, stage: 'verifying', filename })
      return { status: 'saved' as const, filename }
    } catch (error) {
      publishBackupStatus({ phase: 'failed', mode: 'export', operationId, stage: currentStage, filename,
        error: error instanceof Error ? error.message : 'Please try again.' })
      return { status: 'failed' as const }
    } finally { desktopDataOperation = false }
  })

  registerTrustedIpcHandler('data-backup:restore', async (_event, rawPassphrase: unknown) => {
    assertRuntimeAvailable()
    desktopDataOperation = true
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
    } finally { desktopDataOperation = false }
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
    const scope = Sentry.getIsolationScope()
    if (scope.getUser()?.id !== identity?.id) {
      scope.clearBreadcrumbs()
      scope.setLastEventId(undefined)
    }
    Sentry.setUser(identity)
  })
  registerTrustedIpcHandler('telemetry:preferences:get', () => readTelemetryPreferences())
  registerTrustedIpcHandler('telemetry:preferences:set', (_event, value: unknown) => {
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
    VESTRY_DESKTOP_BUILD_ID: app.isPackaged ? app.getVersion() : 'dev',
    VESTRY_DESKTOP_BUSINESS_UPDATES: businessUpdates ? '1' : undefined,
    VESTRY_BUSINESS_SOURCE_SHA: businessSourceSha ?? businessUpdates?.baselineSourceSha,
    VESTRY_BUSINESS_BUNDLE_ID: businessBundleId ?? undefined,
    VESTRY_DESKTOP_DEV: app.isPackaged ? undefined : '1',
    VESTRY_RUNTIME_MODE: 'local_app',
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

async function restartBusinessCode(backendRoot: string, sourceSha: string | null, bundleId: string | null): Promise<void> {
  businessSourceSha = sourceSha
  businessBundleId = bundleId
  Sentry.setTag('business_bundle', bundleId ?? 'bundled')
  Sentry.setTag('business_source_sha', sourceSha ?? businessUpdates?.baselineSourceSha ?? 'bundled')
  await sidecar!.restart(sidecarEnvironment(), backendRoot)
  const url = `http://127.0.0.1:${sidecar!.getStatus().apiPort}/ready`
  await waitForHealth(url)
  const response = await fetch(url, { signal: AbortSignal.timeout(5000) })
  const ready = await response.json()
  if (!response.ok || ready.business_bundle !== (bundleId ?? 'bundled')) throw new Error('Business package did not pass runtime readiness')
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
    { label: 'Overview', click: () => focusOrCreateMainWindow('/quant') },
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
                      enabled: manualUpdateCheck !== null,
                      click: () => manualUpdateCheck?.(),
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

async function boot(): Promise<void> {
  // Dev runs get their own data home so experiments never touch real data.
  const isolatedDataHome = process.env.CI === 'true' ? headlessCiDataHome : undefined
  const dataHome = isolatedDataHome
    ? path.resolve(isolatedDataHome)
    : path.join(app.getPath('appData'), app.isPackaged ? 'Vestry' : 'Vestry-Dev')
  desktopStartupToken = ensureDesktopStartupToken(dataHome)
  const backendLogFile = path.join(app.getPath('logs'), 'vestry-backend.log')
  const preferredApiPort = app.isPackaged
    ? await resolvePackagedApiPort(dataHome, backendLogFile)
    : undefined
  let previousBackendState = 'stopped'
  let businessBootRoot = runtimePaths.backendRoot
  sidecar = new SidecarManager(
    { ...runtimePaths },
    dataHome,
    {
      onStateChange: (status) => {
        if (status.state === 'failed' && previousBackendState !== 'failed' && !shuttingDown) {
          captureSidecarFailure(new Error(status.lastError ?? 'Backend failed'), 'desktop_backend', previousBackendState)
        }
        previousBackendState = status.state
        const win = getLiveMainWindow()
        if (win) {
          win.webContents.send('backend:event', status)
        }
      },
      onLog: () => {},
    },
    backendLogFile,
    preferredApiPort,
    !app.isPackaged
  )

  if (app.isPackaged && appConfig.businessUpdates?.enabled && (!isHeadlessCi || updateE2E)) {
    businessUpdates = new BusinessUpdates(runtimePaths.backendRoot,
      path.join(dataHome, 'business-updates', app.getVersion(), appConfig.updates?.channel ?? 'beta'),
      appConfig.businessUpdates, {
        isStopping: () => shuttingDown,
        complete: releaseBusinessAdmission,
        prepare: async () => {
          if (shuttingDown || businessUpdateInProgress || desktopDataOperation || sidecar!.isRestarting() ||
              sidecar!.getStatus().state !== 'ready' || !sidecar!.isProcessOwner()) return false
          businessUpdateInProgress = true
          try {
            const response = await fetch(`http://127.0.0.1:${sidecar!.getStatus().apiPort}/_desktop/business-update/prepare`, {
              method: 'POST', headers: { 'X-Vestry-Update-Token': desktopStartupToken }, signal: AbortSignal.timeout(5000),
            })
            if (response.status === 409) { businessUpdateInProgress = false; return false }
            if (!response.ok) throw new Error(`Backend update preparation failed: ${response.status}`)
            if (shuttingDown) { businessUpdateInProgress = false; return false }
            return true
          } catch (error) { releaseBusinessAdmission(); throw error }
        },
        restart: restartBusinessCode,
        onEvent: (event, fields) => {
          const log = path.join(app.getPath('logs'), 'vestry-business-updates.log')
          try {
            fs.mkdirSync(path.dirname(log), { recursive: true })
            fs.appendFileSync(log, `${JSON.stringify({ at: new Date().toISOString(), event, ...fields })}\n`, { mode: 0o600 })
          } catch { /* Logging cannot interrupt a code selection or recovery. */ }
          if (event.endsWith('failed') || event.endsWith('restored') || event.endsWith('rejected')) {
            Sentry.captureMessage(`business_update_${event}`, { level: 'warning', extra: fields })
          }
        },
      })
    const selected = businessUpdates.boot()
    // Sidecar was constructed but has not spawned yet.
    businessSourceSha = selected.sourceSha
    businessBundleId = selected.bundleId
    businessBootRoot = selected.backendRoot
  }

  installCsp()
  installPermissionPolicy()
  registerIpc()
  setMenuBarEnabled(readDesktopPreferences().menuBarEnabled, {
    persist: false,
    refreshApplicationMenu: false,
  })
  installApplicationMenu()

  mainWindow = createWindow()
  void mainWindow.loadURL(SPLASH_HTML)
  if (app.isPackaged && appConfig.updates?.enabled) {
    if (!updateE2E?.appRepositoryUrl) {
      autoUpdater.setFeedURL({
        provider: 'custom', updateProvider: ChannelGitHubProvider,
        owner: 'PickleLoumal', repo: 'Vestry-Releases',
        channel: appConfig.updates.channel === 'stable' ? 'latest' : 'beta',
      })
    }
    void setupAutoUpdater(
      appConfig.updates,
      mainWindow,
      path.join(app.getPath('logs'), 'vestry-updates.log'),
      (error) => {
        Sentry.captureException(error, { tags: { stage: 'desktop_update' } })
      },
      publishDesktopUpdateStatus,
      async () => {
        assertRuntimeAvailable()
        shuttingDown = true
        businessUpdates?.stop()
        try {
          await sidecar?.stop()
          if (sidecar && sidecar.getStatus().state !== 'stopped') throw new Error('Backend did not finish shutting down')
        }
        catch (error) {
          shuttingDown = false
          businessUpdates?.start()
          throw error
        }
      }
    )
      .then((controller) => {
        manualUpdateCheck = controller.checkForUpdates
        installApplicationMenu()
      })
      .catch((error) => {
        Sentry.captureException(error, { tags: { stage: 'desktop_update_setup' } })
      })
  }

  // Dev/tsup restarts Electron often; attach to a healthy API when present
  // so Vite's proxy never sees a cold-boot ECONNREFUSED window.
  if (businessBundleId) {
    try {
      await restartBusinessCode(businessBootRoot, businessSourceSha, businessBundleId)
    } catch (error) {
      businessUpdates!.rejectActive()
      const restored = businessUpdates!.boot()
      await restartBusinessCode(restored.backendRoot, restored.sourceSha, restored.bundleId)
      Sentry.captureException(error, { tags: { stage: 'business_update_boot_restored' } })
    }
  } else await sidecar.ensureReady(sidecarEnvironment())
  const status = await sidecar.waitUntilReady()
  if (!status.apiPort) throw new Error('Backend reported ready without an API port')
  const backendUrl = `http://127.0.0.1:${status.apiPort}/`
  await waitForHealth(`${backendUrl}ready`)

  const appUrl = getAppUrl(status.apiPort, pendingNavigationPath ?? '/quant')
  pendingNavigationPath = null
  if (!appUrl) throw new Error('No renderer URL is available')
  const devRendererOrigin = originOf(getDevRendererUrl() ?? '')
  if (devRendererOrigin) await waitForHealth(`${devRendererOrigin}/`)
  await installDesktopStartupCookies(status.apiPort)
  const win = getLiveMainWindow()
  if (win) await win.loadURL(appUrl)
  businessUpdates?.start()
}

function captureSidecarFailure(error: unknown, stage: string, previousState?: string): void {
  const log = readSidecarLog(path.join(app.getPath('logs'), 'vestry-backend.log'))
  Sentry.captureException(error, {
    captureContext: {
      tags: { stage, ...(stage === 'desktop_backend' ? { error_code: 'backend_failed' } : {}) },
      contexts: { backend: { ...sidecar?.getStatus(), previous_state: previousState } },
    },
    attachments: log ? [{ filename: 'vestry-backend.log', data: log, contentType: 'text/plain' }] : [],
  })
}

function handleDesktopBootFailure(error: unknown): void {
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
  app.quit()
}

async function waitForHealth(healthUrl: string, timeoutMs = 60_000): Promise<void> {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      const response = await fetch(healthUrl)
      if (response.ok) return
    } catch {
      // Backend still binding — retry.
    }
    await new Promise((resolve) => setTimeout(resolve, 300))
  }
  throw new Error('Backend health check timed out')
}

app.whenReady().then(() => boot().catch(handleDesktopBootFailure))

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) focusOrCreateMainWindow()
})

app.on('window-all-closed', () => {
  // macOS convention: keep the app (and local services) alive in the Dock.
  if (process.platform !== 'darwin') app.quit()
})

app.on('before-quit', () => { quittingRequested = true })

app.on('will-quit', (event) => {
  if (shuttingDown || !sidecar) return
  // Unpackaged/dev: leave the sidecar running so tsup --watch Electron
  // restarts can attach instantly. Packaged builds always tear it down.
  if (!app.isPackaged) return
  event.preventDefault()
  shuttingDown = true
  businessUpdates?.stop()
  void sidecar
    .stop()
    .catch((error: unknown) => {
      console.error(`[vestry] backend shutdown failed: ${String(error)}`)
    })
    .finally(() => app.exit(0))
})
