import { type BrowserWindow, dialog } from 'electron'
import { autoUpdater } from 'electron-updater'
import * as fs from 'node:fs'
import * as path from 'node:path'
import type { AppConfig } from './paths'
import { resolveUpdatePolicy, type UpdateChannel } from './update-policy'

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
  onFailure: () => void
): Promise<void> {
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
  autoUpdater.allowDowngrade = policy.allowDowngrade
  autoUpdater.allowPrerelease = policy.allowPrerelease
  autoUpdater.channel = policy.feedChannel

  autoUpdater.on('checking-for-update', () => appendUpdateLog(logFile, 'checking'))
  autoUpdater.on('update-available', (info) => {
    appendUpdateLog(logFile, 'available', { version: info.version, channel })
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
        void autoUpdater.downloadUpdate().catch(() => {
          appendUpdateLog(logFile, 'download-rejected', { version: info.version })
          onFailure()
        })
      })
  })
  autoUpdater.on('update-not-available', (info) =>
    appendUpdateLog(logFile, 'current', { version: info.version, channel })
  )
  autoUpdater.on('download-progress', (progress) =>
    appendUpdateLog(logFile, 'download-progress', {
      percent: Math.round(progress.percent),
    })
  )
  autoUpdater.on('error', () => {
    appendUpdateLog(logFile, 'failed', { channel })
    onFailure()
  })
  autoUpdater.on('update-downloaded', (info) => {
    appendUpdateLog(logFile, 'downloaded', { version: info.version, channel })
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

  const check = () => {
    void autoUpdater.checkForUpdates().catch(() => {
      appendUpdateLog(logFile, 'check-rejected', { channel })
      onFailure()
    })
  }
  const firstCheck = setTimeout(check, 30_000)
  firstCheck.unref()
  const interval = setInterval(check, intervalHours * 60 * 60 * 1000)
  interval.unref()
  appendUpdateLog(logFile, 'configured', { channel, intervalHours })
}
