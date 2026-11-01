import * as fs from 'node:fs'
import * as path from 'node:path'
import { recordPreparedUpdate } from './update-journal'
import { downloadingUpdateState, type DesktopUpdateState } from './update-status'
import { parseUpdatePreferences } from './update-preferences'
import type { DesktopUpdatePreferences } from '../../packages/runtime-contracts/src/desktop-updates'

/** Loaded only by the packaged macOS main process, outside app.asar. */
export interface SparkleBinding {
  start(options: string, onEvent: (event: string) => void): string
  getPreferences(): string
  setPreferences(preferences: string): void
  checkForUpdates(): void
  install(): void
  dispose(): void
}

export interface DesktopUpdaterController {
  checkForUpdates(): void
  install(): Promise<void>
  getPreferences(): DesktopUpdatePreferences
  setPreferences(preferences: DesktopUpdatePreferences): void
  dispose(): void
}

export function setupAutoUpdater(options: {
  native: SparkleBinding
  preferences: DesktopUpdatePreferences
  logFile: string
  onFailure: (error: unknown) => void
  onStatusChange: (state: DesktopUpdateState) => void
  onPreferencesChange: (preferences: DesktopUpdatePreferences) => void
  probeFeed?: string
}): DesktopUpdaterController {
  const { native, logFile, onFailure, onStatusChange, onPreferencesChange } = options
  let disposed = false
  const log = (event: string, fields: Record<string, unknown> = {}) => {
    try {
      fs.mkdirSync(path.dirname(logFile), { recursive: true })
      fs.appendFileSync(logFile, `${JSON.stringify({ at: new Date().toISOString(), event, ...fields })}\n`, { mode: 0o600 })
    } catch { /* Diagnostics cannot interrupt Sparkle. */ }
  }
  const publish = (state: DesktopUpdateState) => {
    log('transition', { to: state.phase, ...('version' in state ? { version: state.version } : {}) })
    onStatusChange(state)
  }
  const initial = native.start(JSON.stringify({ ...options.preferences, ...(options.probeFeed ? { probeFeed: options.probeFeed } : {}) }), raw => {
    if (disposed) return
    try {
      const event = JSON.parse(raw)
      switch (event.event) {
        case 'state':
          publish(event.state.phase === 'downloading' ? downloadingUpdateState(event.state.version, {}) : event.state)
          break
        case 'prepared': recordPreparedUpdate(`${logFile}.pending`, event.version); break
        case 'preferences': onPreferencesChange(parseUpdatePreferences(event.preferences)); break
        case 'error':
          publish({ phase: 'failed' })
          log('failed', { error: event.message })
          onFailure(new Error(event.message))
          break
      }
    } catch (error) { onFailure(error) }
  })
  try { onPreferencesChange(parseUpdatePreferences(JSON.parse(initial))) }
  catch (error) { onFailure(error) }
  log('sparkle-started')
  return {
    checkForUpdates: () => { if (!disposed) native.checkForUpdates() },
    // Sparkle's standard Install and Relaunch prompt owns user confirmation.
    // Its NSApplication termination uses the existing bindQuitLifecycle drain.
    install: async () => { if (!disposed) native.install() },
    getPreferences: () => parseUpdatePreferences(JSON.parse(native.getPreferences())),
    setPreferences: preferences => {
      native.setPreferences(JSON.stringify(parseUpdatePreferences(preferences)))
      onPreferencesChange(parseUpdatePreferences(JSON.parse(native.getPreferences())))
    },
    dispose: () => { if (!disposed) { disposed = true; native.dispose() } },
  }
}
