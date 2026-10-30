import { type BrowserWindow, autoUpdater as nativeUpdater, dialog, powerMonitor } from 'electron'
import { autoUpdater, CancellationToken, type UpdateInfo } from 'electron-updater'
import * as fs from 'node:fs'
import * as path from 'node:path'
import { valid, eq } from 'semver'
import type { AppConfig } from './paths'
import { recordPreparedUpdate } from './update-journal'
import { resolveUpdatePolicy } from './update-policy'
import { downloadingUpdateState, type DesktopUpdateState } from './update-status'
import type { DesktopUpdatePreferences } from '../../packages/runtime-contracts/src/desktop-updates'
import type { NativeUpdateUI, UpdateUIAction } from './native-update-ui'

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
    nativeUI?: {
      currentVersion: string
      create: (onAction: (action: UpdateUIAction) => void, onError: (error: unknown) => void) => NativeUpdateUI
      skippedVersions: Partial<Record<DesktopUpdatePreferences['channel'], string>>
      saveSkippedVersions: (versions: Partial<Record<DesktopUpdatePreferences['channel'], string>>) => void
      savePreferences: (preferences: DesktopUpdatePreferences) => void
    }
  },
): Promise<DesktopUpdaterController> {
  let preferences: DesktopUpdatePreferences = options?.preferences ?? {
    autoCheck: true, autoDownload: true, channel: config.channel === 'stable' ? 'stable' : 'beta',
  }
  const configure = () => {
    const policy = resolveUpdatePolicy(preferences.channel)
    options?.configureChannel(preferences.channel)
    // Native manual checks first present release notes. This controller starts
    // background downloads after applying the user's skip/reminder preferences.
    autoUpdater.autoDownload = options?.nativeUI ? false : preferences.autoDownload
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
  let ui: NativeUpdateUI | undefined
  let uiVisible = false
  let releaseNotes = ''
  let checkDismissed = false
  let cancellation: CancellationToken | undefined
  const deferredVersions = new Set<string>()
  const skippedVersions = { ...options?.nativeUI?.skippedVersions }
  const deferred = (version: string) => deferredVersions.has(`${preferences.channel}:${version}`)
    || skippedVersions[preferences.channel] === version
  const renderUI = (show?: 'foreground' | 'background', message?: string) => {
    if (show) uiVisible = true
    ui?.render({ state, currentVersion: options!.nativeUI!.currentVersion,
      releaseNotes, autoDownload: preferences.autoDownload, message }, show)
  }
  const hideUI = () => { uiVisible = false; ui?.hide() }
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
    if (ui) {
      const prompt = next.phase === 'ready' && !deferred(next.version)
        || next.phase === 'available' && !checkDismissed && !deferred(next.version) && (manual || !preferences.autoDownload)
      renderUI(!uiVisible && prompt ? 'background' : undefined)
    }
  }
  const notify = (message: string) => {
    if (ui) { renderUI('foreground', message); return }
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
  listen(autoUpdater, 'update-available', (info: UpdateInfo) => {
    if (state.phase !== 'checking') return
    releaseNotes = typeof info.releaseNotes === 'string' ? info.releaseNotes
      : (info.releaseNotes ?? []).map(note => `## ${note.version}\n\n${note.note ?? ''}`).join('\n\n')
    publish(!ui && preferences.autoDownload
      ? downloadingUpdateState(info.version, { percent: 0 })
      : { phase: 'available', version: info.version })
    if (!ui && !preferences.autoDownload) manual = false
  })
  listen(autoUpdater, 'download-progress', progress => {
    if (state.phase === 'downloading') publish(downloadingUpdateState(state.version, progress))
  })
  listen(autoUpdater, 'update-not-available', () => {
    if (state.phase !== 'checking') return
    publish({ phase: 'idle' })
    failures = 0
    if (manual && !ui) notify('You’re using the latest version of Vestry.')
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
    if (disposed) return
    if (ui && userInitiated) {
      checkDismissed = false
      manual = true
      if ('version' in state) deferredVersions.delete(`${preferences.channel}:${state.version}`)
      // An active transfer or prepared update is reopened, never started twice.
      if (!['idle', 'failed'].includes(state.phase)) { renderUI('foreground'); return }
    }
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
    checkDismissed = false
    lastCheck = now
    attempt++
    publish({ phase: 'checking' })
    if (ui && userInitiated) renderUI('foreground')
    operation = (async () => {
      try {
        const result = await autoUpdater.checkForUpdates()
        // Keep the single-flight owner through native staging, including errors.
        if (result?.downloadPromise) await result.downloadPromise
      } catch (error) { fail(error) }
    })().finally(() => {
      operation = null
      if (state.phase === 'available' && preferences.autoDownload &&
          (!ui || (!manual && !checkDismissed && !deferred(state.version)))) download()
    })
  }
  const download = () => {
    if (disposed || operation || state.phase !== 'available') return
    if (!ui) manual = true
    if (ui) cancellation = new CancellationToken()
    const version = state.version
    publish(downloadingUpdateState(version, { percent: 0 }))
    operation = (async () => {
      try { await autoUpdater.downloadUpdate(cancellation) }
      catch (error) {
        if (cancellation?.cancelled && error instanceof Error && error.message === 'cancelled') {
          if ((state as DesktopUpdateState).phase === 'downloading') publish({ phase: 'available', version })
        } else fail(error)
      }
    })().finally(() => { operation = null; cancellation = undefined })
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
    else autoUpdater.autoDownload = ui ? false : preferences.autoDownload
    if (channelChanged) {
      lastCheck = -Infinity; retryAt = 0; failures = 0
      hideUI()
      publish({ phase: 'idle' })
    } else if (!previous.autoDownload && preferences.autoDownload && !uiVisible &&
        (state.phase !== 'available' || !deferred(state.version))) download()
    if (ui) renderUI()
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
  if (options?.nativeUI) {
    const nativeOptions = options.nativeUI
    ui = nativeOptions.create(action => {
      if (disposed) return
      try {
        switch (action.action) {
          case 'check': check(true); break
          case 'download':
            if (state.phase === 'available') { manual = true; download() }
            break
          case 'install': void install(); break
          case 'cancel':
            if (state.phase === 'checking') { checkDismissed = true; manual = false; hideUI() }
            else if (state.phase === 'downloading') {
              deferredVersions.add(`${preferences.channel}:${state.version}`)
              manual = false
              hideUI()
              cancellation?.cancel()
            }
            break
          case 'skip':
            if (state.phase !== 'available') break
            nativeOptions.saveSkippedVersions({ ...skippedVersions, [preferences.channel]: state.version })
            skippedVersions[preferences.channel] = state.version
            hideUI()
            break
          case 'later':
            if (state.phase === 'draining' || state.phase === 'handing-off') break
            if ('version' in state) deferredVersions.add(`${preferences.channel}:${state.version}`)
            hideUI()
            break
          case 'autoDownload': {
            const next = { ...preferences, autoDownload: action.value }
            nativeOptions.savePreferences(next)
            setPreferences(next)
            break
          }
        }
      } catch (error) {
        onFailure(error)
        renderUI('foreground', 'Could not save this update preference. Please try again.')
      }
    }, error => {
      onFailure(error)
      uiVisible = false
      // Report presentation failures without corrupting the download/install state.
      if (!mainWindow.isDestroyed()) void dialog.showMessageBox(mainWindow, {
        type: 'error', title: 'Vestry updates', message: 'The update window could not open. Please try Check for Updates again.',
        buttons: ['OK'],
      }).catch(onFailure)
    })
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
      ui?.dispose()
      clearTimeout(firstCheck); clearTimeout(handoffTimer); clearInterval(timer)
      listeners.forEach(remove => remove())
    },
  }
}
