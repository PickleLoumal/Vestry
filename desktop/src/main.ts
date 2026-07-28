import {
  BrowserWindow,
  Menu,
  Tray,
  app,
  dialog,
  ipcMain,
  nativeImage,
  session,
  shell,
  type IpcMainInvokeEvent,
} from 'electron'
import * as Sentry from '@sentry/electron/main'
import { randomBytes } from 'node:crypto'
import * as fs from 'node:fs'
import * as path from 'node:path'
import { buildDesktopCsp } from './csp'
import { type DesktopPreferences, normalizeDesktopPreferences } from './desktop-preferences'
import { currentStatus, validateOnline } from './license'
import {
  EMPTY_MENU_BAR_SNAPSHOT,
  formatBudgetUsageHeadline,
  formatRecentChatLabel,
  formatRecentTransactionLabel,
  normalizeMenuBarSnapshot,
  type MenuBarSnapshot,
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
import {
  type DesktopTelemetryPreferences,
  normalizeTelemetryPreferences,
  scrubSentryEvent,
} from './sentry-scrub'
import { SidecarManager, findAvailableLoopbackPort } from './sidecar'
import { setupAutoUpdater } from './updater'

const isHeadlessCi =
  process.env.CI === 'true' && process.env.VESTRY_DESKTOP_HEADLESS === '1'
const headlessCiDataHome = isHeadlessCi
  ? process.env.VESTRY_DESKTOP_DATA_HOME?.trim()
  : undefined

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
let desktopStartupToken = ''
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

function boundedPositiveInteger(value: unknown, fallback: number, maximum: number): number {
  return typeof value === 'number' && Number.isFinite(value)
    ? Math.min(maximum, Math.max(1, Math.floor(value)))
    : fallback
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
  'ChildProcess',
  'ContextLines',
  'ElectronMinidump',
  'LocalVariables',
  'MainProcessSession',
  'PreloadInjection',
  'RendererEventLoopBlock',
  'Screenshots',
  'SentryMinidump',
])

function initializeDesktopSentry(): void {
  if (
    sentryInitialized ||
    !appConfig.sentry?.enabled ||
    !appConfig.sentry.desktopDsn
  ) {
    return
  }
  Sentry.init({
    dsn: appConfig.sentry.desktopDsn,
    environment: appConfig.sentry.environment ?? 'beta',
    release: `com.vestry.desktop@${app.getVersion()}`,
    enableLogs: false,
    profilesSampleRate: 0,
    sendClientReports: false,
    sendDefaultPii: false,
    tracesSampleRate: 0,
    attachScreenshot: false,
    skipOpenTelemetrySetup: true,
    transport: Sentry.makeElectronTransport,
    integrations: (integrations) =>
      integrations.filter((integration) => !DISALLOWED_SENTRY_INTEGRATIONS.has(integration.name)),
    beforeSend: (event, hint) => {
      if (hint) hint.attachments = []
      if (!readTelemetryPreferences().crashReports) return null
      return scrubSentryEvent(
        event as unknown as Record<string, unknown>
      ) as unknown as typeof event
    },
  })
  sentryInitialized = true
}

let mainWindow: BrowserWindow | null = null
let menuBarTray: Tray | null = null
let menuBarSnapshot: MenuBarSnapshot = EMPTY_MENU_BAR_SNAPSHOT
let sidecar: SidecarManager | null = null
let shuttingDown = false
let pendingNavigationPath: string | null = null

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
  html,body{height:100%;margin:0;background:#F3F3F4;color:#18181b;
    font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
    display:flex;align-items:center;justify-content:center;
    -webkit-app-region:drag;-webkit-user-select:none;user-select:none}
  .box{text-align:center}
  .name{font-size:22px;font-weight:600;letter-spacing:-0.02em}
  .hint{margin-top:8px;color:#71717a;font-variant-numeric:tabular-nums}
  .bar{margin:20px auto 0;width:180px;height:2px;background:#e4e4e7;overflow:hidden;border-radius:1px}
  .bar i{display:block;height:100%;width:40%;background:#18181b;border-radius:1px;
    animation:s 1.2s ease-in-out infinite}
  @keyframes s{0%{transform:translateX(-100%)}100%{transform:translateX(350%)}}
</style></head><body><div class="box">
  <div class="name">Vestry</div>
  <div class="hint" id="hint">Starting local services…</div>
  <div class="bar"><i></i></div>
</div></body></html>`)}`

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
    backgroundColor: '#F3F3F4',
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
  if (!isHeadlessCi) {
    win.once('ready-to-show', () => win.show())
  }

  // External links open in the system browser, never in-app.
  win.webContents.setWindowOpenHandler(({ url }) => {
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
  win.webContents.on('render-process-gone', (_event, details) => {
    if (readTelemetryPreferences().crashReports) {
      Sentry.captureMessage('Renderer process exited', {
        level: 'error',
        tags: { reason: details.reason, exit_code: String(details.exitCode) },
      })
    }
  })

  return win
}

function getLiveMainWindow(): BrowserWindow | null {
  const win = mainWindow
  return win && !win.isDestroyed() ? win : null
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
  const csp = buildDesktopCsp(appConfig, {
    allowViteDev: getDevRendererUrl() !== null,
    localConnectOrigins,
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
        'Content-Security-Policy': [csp],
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
  registerTrustedIpcHandler('backend:status', () => sidecar?.getStatus() ?? null)
  registerTrustedIpcHandler('backend:restart', async () => {
    if (!sidecar) return null
    await sidecar.restart(sidecarEnvironment())
    return sidecar.getStatus()
  })

  registerTrustedIpcHandler('data-backup:export', async (_event, rawPassphrase: unknown) => {
    const passphrase = validateBackupPassphrase(rawPassphrase)
    const win = getLiveMainWindow()
    if (!win || !sidecar) throw new Error('Vestry is not ready to create a backup')
    const date = new Date().toISOString().slice(0, 10)
    const result = await dialog.showSaveDialog(win, {
      title: 'Export encrypted Vestry backup',
      defaultPath: path.join(app.getPath('documents'), `Vestry-backup-${date}.vestrybackup`),
      filters: [{ name: 'Vestry encrypted backup', extensions: ['vestrybackup'] }],
      properties: ['createDirectory', 'showOverwriteConfirmation'],
    })
    if (result.canceled || !result.filePath) return { status: 'cancelled' as const }
    const destination = result.filePath.endsWith('.vestrybackup')
      ? result.filePath
      : `${result.filePath}.vestrybackup`
    await sidecar.exportEncryptedBackup(destination, passphrase, app.getVersion())
    return { status: 'saved' as const, filename: path.basename(destination) }
  })

  registerTrustedIpcHandler('data-backup:restore', async (_event, rawPassphrase: unknown) => {
    const passphrase = validateBackupPassphrase(rawPassphrase)
    const win = getLiveMainWindow()
    if (!win || !sidecar) throw new Error('Vestry is not ready to restore a backup')
    const selection = await dialog.showOpenDialog(win, {
      title: 'Restore encrypted Vestry backup',
      filters: [{ name: 'Vestry encrypted backup', extensions: ['vestrybackup'] }],
      properties: ['openFile'],
    })
    const source = selection.filePaths[0]
    if (selection.canceled || !source) return { status: 'cancelled' as const }

    await sidecar.verifyEncryptedBackup(source, passphrase, app.getVersion())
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
    if (confirmation.response !== 1) return { status: 'cancelled' as const }

    await sidecar.restoreEncryptedBackup(source, passphrase, app.getVersion(), sidecarEnvironment())
    const status = sidecar.getStatus()
    const appUrl = getAppUrl(status.apiPort)
    if (appUrl) await win.loadURL(appUrl)
    return { status: 'restored' as const, filename: path.basename(source) }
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
    feedback: {
      enabled: appConfig.feedback?.enabled !== false,
      maxQueuedItems: boundedPositiveInteger(appConfig.feedback?.maxQueuedItems, 20, 20),
      queueTtlDays: boundedPositiveInteger(appConfig.feedback?.queueTtlDays, 7, 7),
    },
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
      click: () => focusOrCreateMainWindow('/settings/budgeting'),
    })
  } else if (menuBarSnapshot.budget?.availability === 'unavailable') {
    template.push({
      label: 'No monthly budget',
      click: () => focusOrCreateMainWindow('/settings/budgeting'),
    })
  } else {
    template.push({
      label: 'Open Vestry to load usage',
      click: () => focusOrCreateMainWindow('/settings/budgeting'),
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
      click: () => focusOrCreateMainWindow('/settings/desktop'),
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
  const preferredApiPort = app.isPackaged ? await findAvailableLoopbackPort() : undefined
  sidecar = new SidecarManager(
    runtimePaths,
    dataHome,
    {
      onStateChange: (status) => {
        const win = getLiveMainWindow()
        if (win) {
          win.webContents.send('backend:event', status)
        }
      },
      onLog: () => {},
    },
    path.join(app.getPath('logs'), 'vestry-backend.log'),
    preferredApiPort,
    !app.isPackaged
  )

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
    void setupAutoUpdater(
      appConfig.updates,
      mainWindow,
      path.join(app.getPath('logs'), 'vestry-updates.log'),
      () => {
        if (readTelemetryPreferences().crashReports) {
          Sentry.captureMessage('Desktop update failed', {
            level: 'error',
            tags: { stage: 'desktop_update' },
          })
        }
      }
    ).catch(() => {
      if (readTelemetryPreferences().crashReports) {
        Sentry.captureMessage('Desktop updater setup failed', {
          level: 'error',
          tags: { stage: 'desktop_update_setup' },
        })
      }
    })
  }

  try {
    // Dev/tsup restarts Electron often; attach to a healthy API when present
    // so Vite's proxy never sees a cold-boot ECONNREFUSED window.
    await sidecar.ensureReady(sidecarEnvironment())
    const status = await sidecar.waitUntilReady()
    if (!status.apiPort) throw new Error('Backend reported ready without an API port')
    const backendUrl = `http://127.0.0.1:${status.apiPort}/`
    await waitForHealth(`${backendUrl}health`)

    const appUrl = getAppUrl(status.apiPort, pendingNavigationPath ?? '/quant')
    pendingNavigationPath = null
    if (!appUrl) throw new Error('No renderer URL is available')
    const devRendererOrigin = originOf(getDevRendererUrl() ?? '')
    if (devRendererOrigin) await waitForHealth(`${devRendererOrigin}/`)
    await installDesktopStartupCookies(status.apiPort)
    const win = getLiveMainWindow()
    if (win) await win.loadURL(appUrl)
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    if (readTelemetryPreferences().crashReports) {
      Sentry.captureException(error, { tags: { stage: 'desktop_boot' } })
    }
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

app.whenReady().then(() =>
  boot().catch((error: unknown) => {
    // boot() handles its own failures; this guards anything thrown before its
    // try block so a startup bug can never strand a windowless zombie again.
    console.error(`[vestry] fatal startup error: ${String(error)}`)
    app.exit(1)
  })
)

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) focusOrCreateMainWindow()
})

app.on('window-all-closed', () => {
  // macOS convention: keep the app (and local services) alive in the Dock.
  if (process.platform !== 'darwin') app.quit()
})

app.on('will-quit', (event) => {
  if (shuttingDown || !sidecar) return
  // Unpackaged/dev: leave the sidecar running so tsup --watch Electron
  // restarts can attach instantly. Packaged builds always tear it down.
  if (!app.isPackaged) return
  event.preventDefault()
  shuttingDown = true
  void sidecar.stop().finally(() => app.exit(0))
})
