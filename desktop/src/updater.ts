import { type BrowserWindow, autoUpdater as nativeUpdater, dialog, powerMonitor } from 'electron'
import { autoUpdater } from 'electron-updater'
import * as fs from 'node:fs'
import * as path from 'node:path'
import { valid, eq } from 'semver'
import type { AppConfig } from './paths'
import { recordPreparedUpdate } from './update-journal'
import { resolveUpdatePolicy } from './update-policy'
import { downloadingUpdateState, type DesktopUpdateState } from './update-status'
import type { DesktopUpdatePreferences } from '../../packages/runtime-contracts/src/desktop-updates'

export interface DesktopUpdaterController {
  checkForUpdates: () => void
  install: () => Promise<void>
  setPreferences: (preferences: DesktopUpdatePreferences) => void
  dispose: () => void
}

function appendUpdateLog(logFile: string, event: string, fields: Record<string, unknown> = {}): void {
  try {
    fs.mkdirSync(path.dirname(logFile), { recursive: true })
    fs.appendFileSync(logFile, `${JSON.stringify({ at: new Date().toISOString(), event, ...fields })}\n`, { mode: 0o600 })
    fs.chmodSync(logFile, 0o600)
  } catch { /* Diagnostics cannot interrupt updates. */ }
}

export async function setupAutoUpdater(
  config: NonNullable<AppConfig['updates']>, mainWindow: BrowserWindow, logFile: string,
  onFailure: (error: unknown) => void, onStatusChange: (status: DesktopUpdateState) => void,
  prepareToInstall: () => Promise<void>, recoverRuntime: () => Promise<void>,
  options?: {
    preferences: DesktopUpdatePreferences
    configureChannel: (channel: DesktopUpdatePreferences['channel']) => void
  },
): Promise<DesktopUpdaterController> {
  let preferences: DesktopUpdatePreferences = options?.preferences ?? {
    autoCheck: true, autoDownload: true, channel: config.channel === 'stable' ? 'stable' : 'beta',
  }
  const configure = () => {
    const policy = resolveUpdatePolicy(preferences.channel)
    options?.configureChannel(preferences.channel)
    autoUpdater.autoDownload = preferences.autoDownload
    autoUpdater.autoInstallOnAppQuit = policy.autoInstallOnAppQuit
    autoUpdater.allowPrerelease = policy.allowPrerelease
    autoUpdater.channel = policy.feedChannel
    // The channel setter enables downgrades; always restore our policy last.
    autoUpdater.allowDowngrade = policy.allowDowngrade
  }
  configure()
  const configuredMinutes = config.checkIntervalMinutes ?? (config.checkIntervalHours ?? 1) * 60
  const intervalMs = Math.max(60, Math.min(1440, Number.isFinite(configuredMinutes) ? configuredMinutes : 60)) * 60_000
  let nativeFeedOrigin: string | null = null
  let state: DesktopUpdateState = { phase: 'idle' }
  let operation: Promise<void> | null = null
  let recovery: Promise<void> | null = null
  let installation: Promise<void> | null = null
  let manual = false
  let disposed = false
  let attempt = 0
  let phaseStart = performance.now()
  let lastCheck = -Infinity
  let retryAt = 0
  let failures = 0
  let handoffTimer: ReturnType<typeof setTimeout> | undefined
  const listeners: Array<() => void> = []
  const listen = (emitter: NodeJS.EventEmitter, name: string, listener: (...args: any[]) => void) => {
    emitter.on(name, listener)
    listeners.push(() => emitter.removeListener(name, listener))
  }
  const publish = (next: DesktopUpdateState) => {
    if (disposed) return
    if (next.phase !== state.phase) {
      appendUpdateLog(logFile, 'transition', { attempt, from: state.phase, to: next.phase,
        elapsedMs: Math.round(performance.now() - phaseStart), ...('version' in next ? { version: next.version } : {}) })
      phaseStart = performance.now()
    }
    state = next
    if (next.phase === 'ready') {
      try { recordPreparedUpdate(`${logFile}.pending`, next.version) } catch (error) { onFailure(error) }
    }
    onStatusChange(next)
  }
  const notify = (message: string) => {
    if (!mainWindow.isDestroyed()) void dialog.showMessageBox(mainWindow, {
      type: 'info', title: 'Vestry updates', message, buttons: ['OK'],
    }).catch(onFailure)
  }
  const fail = (error: unknown) => {
    if (disposed || state.phase === 'failed') return
    const runtimeStopped = state.phase === 'draining' || state.phase === 'handing-off'
    clearTimeout(handoffTimer)
    failures++
    const code = error && typeof error === 'object' && 'code' in error ? String(error.code) : ''
    const needsIntervention = /SIGNATURE|CHECKSUM|EACCES|EPERM/.test(code)
    retryAt = performance.now() + Math.min(intervalMs, 60_000 * 2 ** Math.min(failures - 1, 6))
    if (needsIntervention) retryAt = Infinity
    publish({ phase: 'failed' })
    appendUpdateLog(logFile, 'failed', { attempt, error: String(error), runtimeStopped })
    onFailure(error)
    if (manual && !runtimeStopped) notify('The update could not be applied. Please try again.')
    manual = false
    if (runtimeStopped) {
      // Lifecycle alone decides whether restoration is safe. It never restores
      // a partially stopped runtime or overrides a user's ordinary Quit.
      recovery = Promise.resolve().then(() => installation).then(recoverRuntime).then(() => {
        notify('The update could not be applied. Please try again.')
      }).catch(error => {
        onFailure(error)
        notify('Vestry could not restore its local services. Quit Vestry and open it again.')
      }).finally(() => { recovery = null })
    }
  }
  listen(autoUpdater, 'checking-for-update', () => {
    if (state.phase === 'idle' || state.phase === 'failed') publish({ phase: 'checking' })
  })
  listen(autoUpdater, 'update-available', (info: { version: string }) => {
    if (state.phase !== 'checking') return
    publish(preferences.autoDownload
      ? downloadingUpdateState(info.version, { percent: 0 })
      : { phase: 'available', version: info.version })
    if (!preferences.autoDownload) manual = false
  })
  listen(autoUpdater, 'download-progress', progress => {
    if (state.phase === 'downloading') publish(downloadingUpdateState(state.version, progress))
  })
  listen(autoUpdater, 'update-not-available', () => {
    if (state.phase !== 'checking') return
    publish({ phase: 'idle' })
    failures = 0
    if (manual) notify('You’re using the latest version of Vestry.')
    manual = false
  })
  listen(autoUpdater, 'update-downloaded', (info: { version: string }) => {
    if (state.phase !== 'downloading' || state.version !== info.version) return
    // Bind native readiness to the public feed URL of this staging attempt.
    // Squirrel's event can omit a semantic version; a late prior feed must not win.
    if (process.platform === 'darwin') {
      try { nativeFeedOrigin = new URL(nativeUpdater.getFeedURL()).origin }
      catch (error) { fail(error); return }
    }
    // electron-updater's macOS event means ZIP cached, not Squirrel prepared.
    publish({ phase: process.platform === 'darwin' ? 'staging' : 'ready', version: info.version })
    manual = false
  })
  if (process.platform === 'darwin') {
    listen(nativeUpdater, 'update-downloaded', (_event, _notes, releaseName: string, _date, updateURL: string) => {
      if (state.phase !== 'staging') return
      try { if (new URL(updateURL).origin !== nativeFeedOrigin) return } catch { return }
      if (valid(releaseName) && !eq(releaseName, state.version)) return
      failures = 0
      publish({ phase: 'ready', version: state.version })
    })
  }
  listen(autoUpdater, 'error', fail)

  const check = (userInitiated = false) => {
    if (disposed || operation || installation || recovery) return
    if (!userInitiated && !preferences.autoCheck) return
    if (state.phase === 'available' && userInitiated) {
      download()
      return
    }
    if (state.phase === 'ready') {
      if (userInitiated) notify(`Vestry ${state.version} is ready. It will install when you quit, or choose Restart to Update.`)
      return
    }
    if (!['idle', 'failed', 'available'].includes(state.phase)) return
    const now = performance.now()
    if (!userInitiated && (now < retryAt || now - lastCheck < 60_000)) return
    manual = userInitiated
    lastCheck = now
    attempt++
    publish({ phase: 'checking' })
    operation = (async () => {
      try {
        const result = await autoUpdater.checkForUpdates()
        // Keep the single-flight owner through native staging, including errors.
        if (result?.downloadPromise) await result.downloadPromise
      } catch (error) { fail(error) }
    })().finally(() => {
      operation = null
      if (state.phase === 'available' && preferences.autoDownload) download()
    })
  }
  const download = () => {
    if (disposed || operation || state.phase !== 'available') return
    manual = true
    publish(downloadingUpdateState(state.version, { percent: 0 }))
    operation = (async () => {
      try { await autoUpdater.downloadUpdate() } catch (error) { fail(error) }
    })().finally(() => { operation = null })
  }
  const setPreferences = (next: DesktopUpdatePreferences) => {
    const channelChanged = next.channel !== preferences.channel
    if (disposed || (channelChanged && (operation || installation || recovery ||
        !['idle', 'failed', 'available'].includes(state.phase)))) {
      throw new Error('Wait for the current update to finish before changing release channel.')
    }
    const previous = preferences
    preferences = { ...next }
    if (channelChanged) configure()
    else autoUpdater.autoDownload = preferences.autoDownload
    if (channelChanged) {
      lastCheck = -Infinity; retryAt = 0; failures = 0
      publish({ phase: 'idle' })
    } else if (!previous.autoDownload && preferences.autoDownload) download()
  }
  const install = (): Promise<void> => {
    if (installation) return installation
    if (disposed || state.phase !== 'ready' || recovery) return Promise.resolve()
    const version = state.version
    publish({ phase: 'draining', version })
    installation = (async () => {
      try {
        await prepareToInstall()
        if (disposed || state.phase !== 'draining') return
        publish({ phase: 'handing-off', version })
        // No network request or new candidate selection on the restart path.
        autoUpdater.quitAndInstall()
        if ((state as DesktopUpdateState).phase === 'handing-off') {
          handoffTimer = setTimeout(() => fail(new Error('Native installer did not exit the application')), 30_000)
          handoffTimer.unref()
        }
      } catch (error) { fail(error) }
    })().finally(() => { installation = null })
    return installation
  }
  const wake = () => check()
  listen(powerMonitor, 'resume', wake)
  const firstCheck = setTimeout(wake, 30_000)
  // Normal successful checks retain the configured low frequency; failures retry with backoff.
  const timer = setInterval(() => {
    if (state.phase === 'failed' || performance.now() - lastCheck >= intervalMs) wake()
  }, 60_000)
  firstCheck.unref(); timer.unref()
  appendUpdateLog(logFile, 'configured', { ...preferences, intervalMs })
  return {
    checkForUpdates: () => check(true), install, setPreferences,
    dispose: () => {
      disposed = true
      clearTimeout(firstCheck); clearTimeout(handoffTimer); clearInterval(timer)
      listeners.forEach(remove => remove())
    },
  }
}
