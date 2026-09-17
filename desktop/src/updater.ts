import { type BrowserWindow, dialog } from 'electron'
import { autoUpdater } from 'electron-updater'
import * as fs from 'node:fs'
import * as path from 'node:path'
import type { AppConfig } from './paths'
import { resolveUpdatePolicy, type UpdateChannel } from './update-policy'
import { downloadingUpdateState, type DesktopUpdateState } from './update-status'

export interface DesktopUpdaterController {
  checkForUpdates: () => void
}

function appendUpdateLog(logFile: string, event: string, fields: Record<string, unknown> = {}): void {
  try {
    fs.mkdirSync(path.dirname(logFile), { recursive: true })
    fs.appendFileSync(
      logFile,
      `${JSON.stringify({ at: new Date().toISOString(), event, ...fields })}\n`,
      { mode: 0o600 }
    )
    fs.chmodSync(logFile, 0o600)
  } catch {
    // Update logging must never interrupt the application.
  }
}

export async function setupAutoUpdater(
  config: NonNullable<AppConfig['updates']>,
  mainWindow: BrowserWindow,
  logFile: string,
  onFailure: (error: unknown) => void,
  onStatusChange: (status: DesktopUpdateState) => void
): Promise<DesktopUpdaterController> {
  const channel: UpdateChannel = config.channel === 'stable' ? 'stable' : 'beta'
  const policy = resolveUpdatePolicy(channel)
  const intervalHours =
    typeof config.checkIntervalHours === 'number' &&
    Number.isFinite(config.checkIntervalHours) &&
    config.checkIntervalHours >= 1 &&
    config.checkIntervalHours <= 24
      ? config.checkIntervalHours
      : 4

  autoUpdater.autoDownload = policy.autoDownload
  autoUpdater.autoInstallOnAppQuit = policy.autoInstallOnAppQuit
  autoUpdater.allowPrerelease = policy.allowPrerelease
  autoUpdater.channel = policy.feedChannel
  // electron-updater's channel setter enables downgrades, so apply the
  // release policy after selecting the feed.
  autoUpdater.allowDowngrade = policy.allowDowngrade

  let availableVersion = ''
  let manualCheckPending = false

  const showManualCheckFailure = () => {
    void dialog.showMessageBox(mainWindow, {
      type: 'error',
      title: 'Unable to check for updates',
      message: 'Vestry could not check for updates.',
      detail: 'Check your internet connection and try again.',
      buttons: ['OK'],
      defaultId: 0,
      noLink: true,
    })
  }

  autoUpdater.on('checking-for-update', () => {
    appendUpdateLog(logFile, 'checking')
    onStatusChange({ phase: 'checking' })
  })
  autoUpdater.on('update-available', (info) => {
    manualCheckPending = false
    availableVersion = info.version
    appendUpdateLog(logFile, 'available', { version: info.version, channel })
    onStatusChange({ phase: 'available', version: info.version })
    void dialog
      .showMessageBox(mainWindow, {
        type: 'info',
        title: 'Vestry update available',
        message: `Vestry ${info.version} is available.`,
        detail:
          'Download the signed update now, or choose Later. Vestry will not download or install it without your confirmation.',
        buttons: ['Later', 'Download'],
        defaultId: 1,
        cancelId: 0,
        noLink: true,
      })
      .then((result) => {
        if (result.response !== 1) return
        appendUpdateLog(logFile, 'download-requested', { version: info.version })
        onStatusChange(downloadingUpdateState(info.version, { percent: 0 }))
        void autoUpdater.downloadUpdate().catch((error) => {
          appendUpdateLog(logFile, 'download-rejected', { version: info.version })
          onStatusChange({ phase: 'failed' })
          onFailure(error)
        })
      })
  })
  autoUpdater.on('update-not-available', (info) => {
    const shouldNotify = manualCheckPending
    manualCheckPending = false
    appendUpdateLog(logFile, 'current', { version: info.version, channel })
    onStatusChange({ phase: 'idle' })
    if (shouldNotify) {
      void dialog.showMessageBox(mainWindow, {
        type: 'info',
        title: 'Vestry is up to date',
        message: 'No updates are available for this installation.',
        detail: `Current version: ${autoUpdater.currentVersion.version}`,
        buttons: ['OK'],
        defaultId: 0,
        noLink: true,
      })
    }
  })
  autoUpdater.on('download-progress', (progress) => {
    appendUpdateLog(logFile, 'download-progress', {
      percent: Math.round(progress.percent),
    })
    onStatusChange(downloadingUpdateState(availableVersion, progress))
  })
  autoUpdater.on('error', (error) => {
    const shouldNotify = manualCheckPending
    manualCheckPending = false
    appendUpdateLog(logFile, 'failed', { channel })
    onStatusChange({ phase: 'failed' })
    onFailure(error)
    if (shouldNotify) showManualCheckFailure()
  })
  autoUpdater.on('update-downloaded', (info) => {
    appendUpdateLog(logFile, 'downloaded', { version: info.version, channel })
    onStatusChange({ phase: 'ready', version: info.version })
    void dialog
      .showMessageBox(mainWindow, {
        type: 'info',
        title: 'Vestry update ready',
        message: `Vestry ${info.version} is ready to install.`,
        detail:
          'Restart now to apply the signed update. Choosing Later leaves the current version installed.',
        buttons: ['Later', 'Restart now'],
        defaultId: 1,
        cancelId: 0,
        noLink: true,
      })
      .then((result) => {
        if (result.response === 1) {
          appendUpdateLog(logFile, 'installing', { version: info.version })
          autoUpdater.quitAndInstall()
        }
      })
  })

  const check = (manual = false) => {
    if (manual) {
      manualCheckPending = true
      appendUpdateLog(logFile, 'manual-check-requested', { channel })
    }
    void autoUpdater.checkForUpdates().catch(() => {
      appendUpdateLog(logFile, 'check-rejected', { channel })
    })
  }
  const firstCheck = setTimeout(check, 30_000)
  firstCheck.unref()
  const interval = setInterval(check, intervalHours * 60 * 60 * 1000)
  interval.unref()
  appendUpdateLog(logFile, 'configured', { channel, intervalHours })
  return { checkForUpdates: () => check(true) }
}
