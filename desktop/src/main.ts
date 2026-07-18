import {
  BrowserWindow,
  Menu,
  app,
  dialog,
  ipcMain,
  session,
  shell,
} from 'electron'
import * as Sentry from '@sentry/electron/main'
import * as fs from 'node:fs'
import * as path from 'node:path'
import {
  clearSecret,
  decryptSecretsForEnv,
  getSecretsStatus,
  isAllowedSecretKey,
  setSecret,
} from './keystore'
import { buildDesktopCsp } from './csp'
import { currentStatus, validateOnline } from './license'
import { loadAppConfig, resolveRuntimePaths } from './paths'
import {
  type DesktopTelemetryPreferences,
  normalizeTelemetryPreferences,
  scrubSentryEvent,
} from './sentry-scrub'
import { SidecarManager } from './sidecar'

const runtimePaths = resolveRuntimePaths()
const appConfig = loadAppConfig(runtimePaths.appConfigFile)

function boundedPositiveInteger(value: unknown, fallback: number, maximum: number): number {
  return typeof value === 'number' && Number.isFinite(value)
    ? Math.min(maximum, Math.max(1, Math.floor(value)))
    : fallback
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
  fs.mkdirSync(path.dirname(telemetryPreferencesFile()), { recursive: true })
  fs.writeFileSync(telemetryPreferencesFile(), JSON.stringify(normalized, null, 2), {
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
    !readTelemetryPreferences().crashReports ||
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
      integrations.filter(
        (integration) => !DISALLOWED_SENTRY_INTEGRATIONS.has(integration.name)
      ),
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
let sidecar: SidecarManager | null = null
let shuttingDown = false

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
    },
  })

  win.once('closed', () => {
    if (mainWindow === win) mainWindow = null
  })
  win.once('ready-to-show', () => win.show())

  // External links open in the system browser, never in-app.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('http://') || url.startsWith('https://')) {
      void shell.openExternal(url)
    }
    return { action: 'deny' }
  })
  win.webContents.on('will-navigate', (event, url) => {
    if (!isAllowedOrigin(url)) {
      event.preventDefault()
      if (url.startsWith('http')) void shell.openExternal(url)
    }
  })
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

function focusOrCreateMainWindow(): void {
  const current = getLiveMainWindow()
  if (current) {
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
    void win.loadURL(getAppUrl(status.apiPort) ?? SPLASH_HTML)
  } else {
    void win.loadURL(SPLASH_HTML)
  }
}

function isAllowedOrigin(url: string): boolean {
  if (url.startsWith('data:')) return true
  try {
    const parsed = new URL(url)
    return parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost'
  } catch {
    return false
  }
}

function getDevRendererUrl(): string | null {
  if (app.isPackaged) return null
  const raw = process.env.VESTRY_DESKTOP_RENDERER_URL?.trim()
  if (!raw) return null

  try {
    const url = new URL(raw)
    if (!isAllowedOrigin(url.href)) return null
    return url.href
  } catch {
    return null
  }
}

function getAppUrl(apiPort: number | null): string | null {
  const devRendererUrl = getDevRendererUrl()
  if (devRendererUrl) return devRendererUrl
  return apiPort ? `http://127.0.0.1:${apiPort}/quant` : null
}

// ---------------------------------------------------------------------------
// CSP for responses served by the local backend
// ---------------------------------------------------------------------------

function installCsp(): void {
  const csp = buildDesktopCsp(appConfig, {
    allowViteDev: getDevRendererUrl() !== null,
  })

  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    const isLocalDoc =
      details.resourceType === 'mainFrame' && isAllowedOrigin(details.url)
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

// ---------------------------------------------------------------------------
// IPC surface (must stay in sync with preload.ts)
// ---------------------------------------------------------------------------

function registerIpc(): void {
  ipcMain.handle('backend:status', () => sidecar?.getStatus() ?? null)
  ipcMain.handle('backend:restart', async () => {
    if (!sidecar) return null
    await sidecar.restart(sidecarEnvironment())
    return sidecar.getStatus()
  })

  ipcMain.handle('secrets:status', () => getSecretsStatus())
  ipcMain.handle('secrets:set', (_event, name: unknown, value: unknown) => {
    if (typeof name !== 'string' || !isAllowedSecretKey(name)) {
      throw new Error(`Unknown secret: ${String(name)}`)
    }
    if (typeof value !== 'string' || value.trim().length === 0) {
      throw new Error('Secret value must be a non-empty string')
    }
    setSecret(name, value.trim())
    return getSecretsStatus()
  })
  ipcMain.handle('secrets:clear', (_event, name: unknown) => {
    if (typeof name !== 'string' || !isAllowedSecretKey(name)) {
      throw new Error(`Unknown secret: ${String(name)}`)
    }
    clearSecret(name)
    return getSecretsStatus()
  })

  ipcMain.handle('license:status', () => currentStatus(appConfig))
  ipcMain.handle('license:validate', (_event, accessToken: unknown) =>
    validateOnline(appConfig, typeof accessToken === 'string' ? accessToken : null)
  )

  ipcMain.handle('app:info', () => ({
    version: app.getVersion(),
    platform: process.platform,
    architecture: process.arch,
    packaged: app.isPackaged,
    feedback: {
      enabled: appConfig.feedback?.enabled !== false,
      maxQueuedItems: boundedPositiveInteger(appConfig.feedback?.maxQueuedItems, 20, 20),
      queueTtlDays: boundedPositiveInteger(appConfig.feedback?.queueTtlDays, 7, 7),
    },
  }))

  ipcMain.handle('telemetry:preferences:get', () => readTelemetryPreferences())
  ipcMain.handle('telemetry:preferences:set', async (_event, value: unknown) => {
    if (
      typeof value !== 'object' ||
      value === null ||
      !('crashReports' in value) ||
      typeof value.crashReports !== 'boolean' ||
      !('consentGranted' in value) ||
      typeof value.consentGranted !== 'boolean'
    ) {
      throw new Error('Invalid telemetry preferences')
    }
    const previousPreferences = readTelemetryPreferences()
    const nextPreferences = normalizeTelemetryPreferences({
      crashReports: value.crashReports,
      consentGranted: value.consentGranted,
    })
    writeTelemetryPreferences(nextPreferences)
    initializeDesktopSentry()
    if (
      sidecar &&
      appConfig.sentry?.sidecarDsn &&
      previousPreferences.crashReports !== nextPreferences.crashReports
    ) {
      await sidecar.restart(sidecarEnvironment())
    }
  })

  ipcMain.handle('session-context-menu:show', (event, options: unknown) => {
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
  return {
    ...decryptSecretsForEnv(),
    VESTRY_DESKTOP_BUILD_ID: app.isPackaged ? app.getVersion() : 'dev',
    VESTRY_DESKTOP_DEV: app.isPackaged ? undefined : '1',
    SENTRY_DSN:
      appConfig.sentry?.enabled && readTelemetryPreferences().crashReports
        ? appConfig.sentry.sidecarDsn
        : undefined,
    SENTRY_ENVIRONMENT: appConfig.sentry?.environment ?? 'beta',
    SENTRY_RELEASE: `com.vestry.desktop@${app.getVersion()}`,
  }
}

function openFeedback(): void {
  const win = getLiveMainWindow()
  if (win) {
    win.webContents.send('feedback:open')
    win.show()
    win.focus()
  }
}

function installApplicationMenu(): void {
  const template: Electron.MenuItemConstructorOptions[] = [
    ...(process.platform === 'darwin'
      ? [{ label: app.name, submenu: [{ role: 'about' as const }, { type: 'separator' as const }, { role: 'quit' as const }] }]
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
  initializeDesktopSentry()
  installCsp()
  registerIpc()
  installApplicationMenu()

  if (app.isPackaged && appConfig.updates?.enabled) {
    try {
      const { autoUpdater } = await import('electron-updater')
      void autoUpdater.checkForUpdatesAndNotify().catch(() => {})
    } catch {
      // Updater misconfigured (e.g. placeholder repo) — never block boot.
    }
  }

  mainWindow = createWindow()
  void mainWindow.loadURL(SPLASH_HTML)

  // Dev runs get their own data home so experiments never touch real data.
  const dataHome = path.join(
    app.getPath('appData'),
    app.isPackaged ? 'Vestry' : 'Vestry-Dev'
  )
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
    path.join(app.getPath('logs'), 'vestry-backend.log')
  )

  try {
    // Dev/tsup restarts Electron often; attach to a healthy API when present
    // so Vite's proxy never sees a cold-boot ECONNREFUSED window.
    await sidecar.ensureReady(sidecarEnvironment())
    const status = await sidecar.waitUntilReady()
    if (!status.apiPort) throw new Error('Backend reported ready without an API port')
    const backendUrl = `http://127.0.0.1:${status.apiPort}/`
    await waitForHealth(`${backendUrl}health`)

    const appUrl = getAppUrl(status.apiPort)
    if (!appUrl) throw new Error('No renderer URL is available')
    if (appUrl !== backendUrl) await waitForHealth(appUrl)
    const win = getLiveMainWindow()
    if (win) await win.loadURL(appUrl)
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    if (readTelemetryPreferences().crashReports) {
      Sentry.captureException(error, { tags: { stage: 'desktop_boot' } })
    }
    dialog.showErrorBox(
      'Vestry failed to start',
      `${message}\n\nLog file: ${path.join(app.getPath('logs'), 'vestry-backend.log')}`
    )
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

app.whenReady().then(boot)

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
