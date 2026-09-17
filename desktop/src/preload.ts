import { contextBridge, ipcRenderer } from 'electron'
import type { MenuBarSnapshot } from './menu-bar-content'
import { DESKTOP_NAVIGATION_CHANNELS, type DesktopNavigationState } from './navigation'
import type { DesktopUpdateStatus } from './update-status'

export type { DesktopNavigationState } from './navigation'

/**
 * The only bridge between the renderer (the regular Vestry web app) and
 * the desktop shell. Typed mirror lives at
 * frontend/src/types/vestry-desktop.d.ts — keep both in sync.
 *
 * Provider credentials deliberately do not cross this device-level bridge;
 * the renderer manages them through the authenticated user API.
 */

export interface BackendStatus {
  state: 'stopped' | 'starting' | 'ready' | 'failed'
  apiPort: number | null
  pgPort: number | null
  pid: number | null
  lastError: string | null
}

export type SessionContextMenuAction = 'open' | 'rename' | 'pin' | 'unpin' | 'archive' | 'delete'

export interface DesktopPerformanceSnapshot {
  sampledAt: number
  processes: Array<{
    pid: number
    type: string
    cpuPercent: number
    workingSetSizeKb: number
    peakWorkingSetSizeKb: number
    privateBytesKb: number
  }>
}

export interface DesktopBackupResult {
  status: 'saved' | 'restored' | 'cancelled'
  filename?: string
}

export interface DesktopChatImage {
  id: string
  name: string
  url: string
  detail: 'high'
}

export interface DesktopMenuBarPreferences {
  supported: boolean
  enabled: boolean
}

const api = {
  getAppInfo: (): Promise<{
    version: string
    platform: string
    architecture: string
    packaged: boolean
    feedback: {
      enabled: boolean
      apiUrl: string | null
      maxQueuedItems: number
      queueTtlDays: number
    }
    privacy: {
      supabaseRegion: string
      supabaseRetention: string
      sentryRetention: string
      privacyNoticeUrl: string | null
      privacyRequestUrl: string | null
    }
  }> => ipcRenderer.invoke('app:info'),

  getPerformanceSnapshot: (): Promise<DesktopPerformanceSnapshot> =>
    ipcRenderer.invoke('performance:snapshot'),

  setTelemetryUser: (user: { id: string; username: string } | null): Promise<void> =>
    ipcRenderer.invoke('telemetry:user:set', user),

  getTelemetryPreferences: (): Promise<{
    productAnalytics: boolean
    crashReports: boolean
    consentGranted: boolean
  }> => ipcRenderer.invoke('telemetry:preferences:get'),

  setTelemetryPreferences: (preferences: {
    productAnalytics: boolean
    crashReports: boolean
    consentGranted: boolean
  }): Promise<void> => ipcRenderer.invoke('telemetry:preferences:set', preferences),

  getMenuBarPreferences: (): Promise<DesktopMenuBarPreferences> =>
    ipcRenderer.invoke('menu-bar:preferences:get'),

  setMenuBarPreferences: (preferences: {
    enabled: boolean
  }): Promise<DesktopMenuBarPreferences> =>
    ipcRenderer.invoke('menu-bar:preferences:set', preferences),

  updateMenuBarSnapshot: (snapshot: MenuBarSnapshot): Promise<void> =>
    ipcRenderer.invoke('menu-bar:snapshot:update', snapshot),

  getUpdateStatus: (): Promise<DesktopUpdateStatus> => ipcRenderer.invoke('update:status:get'),

  onUpdateStatus: (callback: (status: DesktopUpdateStatus) => void): (() => void) => {
    const handler = (_event: unknown, status: DesktopUpdateStatus) => callback(status)
    ipcRenderer.on('update:status', handler)
    return () => ipcRenderer.removeListener('update:status', handler)
  },

  onNavigate: (callback: (path: string) => void): (() => void) => {
    const handler = (_event: unknown, navigationPath: unknown) => {
      if (typeof navigationPath === 'string') callback(navigationPath)
    }
    ipcRenderer.on('navigation:open', handler)
    return () => ipcRenderer.removeListener('navigation:open', handler)
  },

  onReportProblem: (callback: () => void): (() => void) => {
    const handler = () => callback()
    ipcRenderer.on('feedback:open', handler)
    return () => ipcRenderer.removeListener('feedback:open', handler)
  },

  getBackendStatus: (): Promise<BackendStatus | null> => ipcRenderer.invoke('backend:status'),

  restartBackend: (): Promise<BackendStatus | null> => ipcRenderer.invoke('backend:restart'),

  exportDataBackup: (passphrase: string): Promise<DesktopBackupResult> =>
    ipcRenderer.invoke('data-backup:export', passphrase),

  restoreDataBackup: (passphrase: string): Promise<DesktopBackupResult> =>
    ipcRenderer.invoke('data-backup:restore', passphrase),

  pickChatImages: (): Promise<DesktopChatImage[]> => ipcRenderer.invoke('chat:images:pick'),

  getNavigationState: (): Promise<DesktopNavigationState> =>
    ipcRenderer.invoke(DESKTOP_NAVIGATION_CHANNELS.getState),

  goBack: (): Promise<void> => ipcRenderer.invoke(DESKTOP_NAVIGATION_CHANNELS.goBack),

  goForward: (): Promise<void> => ipcRenderer.invoke(DESKTOP_NAVIGATION_CHANNELS.goForward),

  onNavigationStateChanged: (callback: (state: DesktopNavigationState) => void): (() => void) => {
    const handler = (_event: unknown, state: DesktopNavigationState) => callback(state)
    ipcRenderer.on(DESKTOP_NAVIGATION_CHANNELS.stateChanged, handler)
    return () => ipcRenderer.removeListener(DESKTOP_NAVIGATION_CHANNELS.stateChanged, handler)
  },

  onBackendEvent: (callback: (status: BackendStatus) => void): (() => void) => {
    const handler = (_event: unknown, status: BackendStatus) => callback(status)
    ipcRenderer.on('backend:event', handler)
    return () => {
      ipcRenderer.removeListener('backend:event', handler)
    }
  },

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
