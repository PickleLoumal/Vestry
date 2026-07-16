import { contextBridge, ipcRenderer } from 'electron'

/**
 * The only bridge between the renderer (the regular Vestry web app) and
 * the desktop shell. Typed mirror lives at
 * frontend/src/types/vestry-desktop.d.ts — keep both in sync.
 *
 * Secrets are write-only from the renderer: it can set/clear keys and see
 * which ones exist, but plaintext never crosses this boundary outward.
 */

export interface BackendStatus {
  state: 'stopped' | 'starting' | 'ready' | 'failed'
  apiPort: number | null
  pgPort: number | null
  pid: number | null
  lastError: string | null
}

export type SessionContextMenuAction =
  | 'open'
  | 'rename'
  | 'pin'
  | 'unpin'
  | 'archive'
  | 'delete'

const api = {
  getAppInfo: (): Promise<{
    version: string
    platform: string
    architecture: string
    packaged: boolean
    feedback: { enabled: boolean; maxQueuedItems: number; queueTtlDays: number }
  }> =>
    ipcRenderer.invoke('app:info'),

  getTelemetryPreferences: (): Promise<{ crashReports: boolean; consentGranted: boolean }> =>
    ipcRenderer.invoke('telemetry:preferences:get'),

  setTelemetryPreferences: (preferences: {
    crashReports: boolean
    consentGranted: boolean
  }): Promise<void> =>
    ipcRenderer.invoke('telemetry:preferences:set', preferences),

  onReportProblem: (callback: () => void): (() => void) => {
    const handler = () => callback()
    ipcRenderer.on('feedback:open', handler)
    return () => ipcRenderer.removeListener('feedback:open', handler)
  },

  getBackendStatus: (): Promise<BackendStatus | null> =>
    ipcRenderer.invoke('backend:status'),

  restartBackend: (): Promise<BackendStatus | null> =>
    ipcRenderer.invoke('backend:restart'),

  onBackendEvent: (callback: (status: BackendStatus) => void): (() => void) => {
    const handler = (_event: unknown, status: BackendStatus) => callback(status)
    ipcRenderer.on('backend:event', handler)
    return () => {
      ipcRenderer.removeListener('backend:event', handler)
    }
  },

  getSecretsStatus: (): Promise<Record<string, boolean>> =>
    ipcRenderer.invoke('secrets:status'),

  setSecret: (name: string, value: string): Promise<Record<string, boolean>> =>
    ipcRenderer.invoke('secrets:set', name, value),

  clearSecret: (name: string): Promise<Record<string, boolean>> =>
    ipcRenderer.invoke('secrets:clear', name),

  getLicenseStatus: (): Promise<unknown> => ipcRenderer.invoke('license:status'),

  validateLicense: (accessToken: string | null): Promise<unknown> =>
    ipcRenderer.invoke('license:validate', accessToken),

  showSessionContextMenu: (options: {
    canModify: boolean
    isPinned: boolean
  }): Promise<SessionContextMenuAction | null> =>
    ipcRenderer.invoke('session-context-menu:show', options),
}

export type VestryDesktopApi = typeof api

contextBridge.exposeInMainWorld('vestryDesktop', api)
