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

const api = {
  getAppInfo: (): Promise<{ version: string; platform: string; packaged: boolean }> =>
    ipcRenderer.invoke('app:info'),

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
}

export type VestryDesktopApi = typeof api

contextBridge.exposeInMainWorld('vestryDesktop', api)
