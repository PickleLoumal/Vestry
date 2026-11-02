import { contextBridge, ipcRenderer } from 'electron'
import type { DesktopBackupResult, DesktopBackupStatus } from '../../packages/runtime-contracts/src/desktop-backup'
import type { DiagnosticUser } from '../../packages/telemetry/sentry'
import type { MenuBarSnapshot } from './menu-bar-content'
import { DESKTOP_NAVIGATION_CHANNELS, type DesktopNavigationState } from './navigation'
import type { DesktopUpdateStatus } from './update-status'
import type { DesktopUpdatePreferences, DesktopUpdateSettings } from '../../packages/runtime-contracts/src/desktop-updates'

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

export type { DesktopBackupResult } from '../../packages/runtime-contracts/src/desktop-backup'

export interface DesktopMenuBarPreferences {
  supported: boolean
  enabled: boolean
}

const api = {
  reportStartupPhase: (phase: string, rendererMs: number): Promise<void> => ipcRenderer.invoke('startup:phase', phase, rendererMs),
  reportBootstrap: (successful = true): Promise<void> => ipcRenderer.invoke('workspace:bootstrap', successful),
  setWorkspaceBackground: (color: string): Promise<void> => ipcRenderer.invoke('workspace:background', color),
  getAppInfo: (): Promise<{
    version: string
    platform: string
    architecture: string
    packaged: boolean
    privacy: {
      supabaseRegion: string
      supabaseRetention: string
      sentryRetention: string
      privacyNoticeUrl: string | null
      privacyRequestUrl: string | null
    }
  }> => ipcRenderer.invoke('app:info'),

  openMessagesPrivacySettings: (): Promise<void> => ipcRenderer.invoke('messages:open-privacy-settings'),
  onMessagesAccessGranted: (callback: () => void): (() => void) => {
    const handler = () => callback()
    ipcRenderer.on('messages:access-granted', handler)
    return () => ipcRenderer.removeListener('messages:access-granted', handler)
  },
  onMessagesAccessError: (callback: () => void): (() => void) => {
    const listener = () => callback()
    ipcRenderer.on('messages:access-error', listener)
    return () => ipcRenderer.removeListener('messages:access-error', listener)
  },
  openMessagesContactsSettings: (): Promise<void> => ipcRenderer.invoke('messages:open-contacts-settings'),

  getPerformanceSnapshot: (): Promise<DesktopPerformanceSnapshot> =>
    ipcRenderer.invoke('performance:snapshot'),

  setTelemetryUser: (user: DiagnosticUser | null): Promise<void> =>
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

  nativeUpdateUI: process.platform === 'darwin',
  installUpdate: (): Promise<void> => ipcRenderer.invoke('update:install'),
  checkForUpdates: (): Promise<void> => ipcRenderer.invoke('update:check'),
  getUpdatePreferences: (): Promise<DesktopUpdateSettings> => ipcRenderer.invoke('update:preferences:get'),
  setUpdatePreferences: (preferences: DesktopUpdatePreferences): Promise<DesktopUpdateSettings> =>
    ipcRenderer.invoke('update:preferences:set', preferences),
  getUpdateStatus: (): Promise<DesktopUpdateStatus> => ipcRenderer.invoke('update:status:get'),
  onUpdatePreferences: (callback: (preferences: DesktopUpdateSettings) => void): (() => void) => {
    const handler = (_event: unknown, preferences: DesktopUpdateSettings) => callback(preferences)
    ipcRenderer.on('update:preferences', handler)
    return () => ipcRenderer.removeListener('update:preferences', handler)
  },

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
  waitForBackendReady: (): Promise<void> => ipcRenderer.invoke('backend:wait-ready'),
  setThemeSource: (theme: 'light' | 'dark' | 'system'): Promise<void> =>
    ipcRenderer.invoke('appearance:set-theme', theme),

  exportDataBackup: (passphrase: string): Promise<DesktopBackupResult> =>
    ipcRenderer.invoke('data-backup:export', passphrase),

  restoreDataBackup: (passphrase: string): Promise<DesktopBackupResult> =>
    ipcRenderer.invoke('data-backup:restore', passphrase),

  getBackupStatus: (): Promise<DesktopBackupStatus> => ipcRenderer.invoke('data-backup:status:get'),
  acknowledgeBackupStatus: (operationId: string): Promise<void> =>
    ipcRenderer.invoke('data-backup:status:ack', operationId),
  onBackupStatus: (callback: (status: DesktopBackupStatus) => void): (() => void) => {
    const handler = (_event: unknown, status: DesktopBackupStatus) => callback(status)
    ipcRenderer.on('data-backup:status', handler)
    return () => ipcRenderer.removeListener('data-backup:status', handler)
  },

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
