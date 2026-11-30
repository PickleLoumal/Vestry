/**
 * Bridge exposed by the Electron preload script (desktop/src/preload.ts).
 * Present only when the app runs inside the Vestry desktop shell —
 * always feature-detect via `window.vestryDesktop`.
 */

import type { DesktopBackupResult, DesktopBackupStatus } from '../../../packages/runtime-contracts/src/desktop-backup'
import type { DiagnosticUser } from '../../../packages/telemetry/sentry'
import type { DesktopUpdatePreferences, DesktopUpdateSettings } from '../../../packages/runtime-contracts/src/desktop-updates'
export type { DesktopUpdatePreferences, DesktopUpdateSettings } from '../../../packages/runtime-contracts/src/desktop-updates'
export type { DesktopBackupResult, DesktopBackupStatus, DesktopBackupStage } from '../../../packages/runtime-contracts/src/desktop-backup'

export interface DesktopBackendStatus {
  failureReportingOwned?: boolean
  state: 'stopped' | 'starting' | 'ready' | 'failed'
  apiPort: number | null
  pgPort: number | null
  pid: number | null
  lastError: string | null
}

export interface DesktopLicenseStatus {
  state: 'valid' | 'grace' | 'expired' | 'unconfigured'
  enforced: boolean
  lastValidatedAt: string | null
  graceDays: number
  daysRemaining: number | null
  plan: string | null
}

export type DesktopSessionContextMenuAction =
  | 'open'
  | 'rename'
  | 'pin'
  | 'unpin'
  | 'archive'
  | 'delete'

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

export interface DesktopChatImage {
  id: string
  name: string
  url: string
  detail: 'high'
}

export interface DesktopNavigationState {
  canGoBack: boolean
  canGoForward: boolean
}

export interface DesktopMenuBarPreferences {
  supported: boolean
  enabled: boolean
}

export type DesktopUpdateStatus =
  | { phase: 'idle' | 'checking'; sequence: number }
  | { phase: 'available'; sequence: number; version: string }
  | {
      phase: 'downloading'
      sequence: number
      version: string
      percent: number
      transferred: number
      total: number
      bytesPerSecond: number
    }
  | { phase: 'staging' | 'ready' | 'draining' | 'handing-off'; sequence: number; version: string }
  | { phase: 'failed'; sequence: number }

export type DesktopMenuBarBudgetSnapshot =
  | {
      availability: 'available'
      month: string
      asOfDate: string
      spent: number
      totalAmount: number
    }
  | {
      availability: 'unavailable'
      month: string
      asOfDate: string
      reason: 'no_effective_plan'
    }

export interface DesktopMenuBarRecentChat {
  sessionId: string
  title: string
}

export interface DesktopMenuBarRecentTransaction {
  transactionId: string
  title: string
  accountName: string
  transactionType: 'expense' | 'income' | 'transfer'
  amount: number
  currency: string
}

export interface DesktopMenuBarSnapshot {
  budget: DesktopMenuBarBudgetSnapshot | null
  recentChats: DesktopMenuBarRecentChat[] | null
  recentTransactions: DesktopMenuBarRecentTransaction[] | null
}

export interface VestryDesktopApi {
  nativeUpdateUI?: boolean
  onUpdatePreferences?(callback: (preferences: DesktopUpdateSettings) => void): () => void
  reportStartupPhase?(phase: string, rendererMs: number): Promise<void>
  reportBootstrap?(successful?: boolean): Promise<void>
  setWorkspaceBackground?(color: string): Promise<void>
  setThemeSource?(theme: 'light' | 'dark' | 'system'): Promise<void>
  getAppInfo(): Promise<{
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
  }>
  openMessagesPrivacySettings?(): Promise<void>
  onMessagesAccessError?(callback: () => void): () => void
  onMessagesAccessGranted?(callback: () => void): () => void
  openMessagesContactsSettings?(): Promise<void>
  getPerformanceSnapshot(): Promise<DesktopPerformanceSnapshot>
  setTelemetryUser(user: DiagnosticUser | null): Promise<void>
  getTelemetryPreferences(): Promise<{
    productAnalytics: boolean
    crashReports: boolean
    consentGranted: boolean
  }>
  setTelemetryPreferences(preferences: {
    productAnalytics: boolean
    crashReports: boolean
    consentGranted: boolean
  }): Promise<void>
  getMenuBarPreferences(): Promise<DesktopMenuBarPreferences>
  setMenuBarPreferences(preferences: {
    enabled: boolean
  }): Promise<DesktopMenuBarPreferences>
  updateMenuBarSnapshot(snapshot: DesktopMenuBarSnapshot): Promise<void>
  installUpdate(): Promise<void>
  checkForUpdates(): Promise<void>
  getUpdatePreferences(): Promise<DesktopUpdateSettings>
  setUpdatePreferences(preferences: DesktopUpdatePreferences): Promise<DesktopUpdateSettings>
  getUpdateStatus(): Promise<DesktopUpdateStatus>
  onUpdateStatus(callback: (status: DesktopUpdateStatus) => void): () => void
  onNavigate(callback: (path: string) => void): () => void
  onReportProblem(callback: () => void): () => void
  getBackendStatus(): Promise<DesktopBackendStatus | null>
  waitForBackendReady(): Promise<void>
  exportDataBackup(passphrase: string): Promise<DesktopBackupResult>
  restoreDataBackup(passphrase: string): Promise<DesktopBackupResult>
  getBackupStatus(): Promise<DesktopBackupStatus>
  acknowledgeBackupStatus(operationId: string): Promise<void>
  onBackupStatus(callback: (status: DesktopBackupStatus) => void): () => void
  pickChatImages(): Promise<DesktopChatImage[]>
  getNavigationState(): Promise<DesktopNavigationState>
  goBack(): Promise<void>
  goForward(): Promise<void>
  onNavigationStateChanged(callback: (state: DesktopNavigationState) => void): () => void
  onBackendEvent(callback: (status: DesktopBackendStatus) => void): () => void
  getLicenseStatus(): Promise<DesktopLicenseStatus>
  validateLicense(accessToken: string | null): Promise<DesktopLicenseStatus>
  showSessionContextMenu(options: {
    canModify: boolean
    isPinned: boolean
  }): Promise<DesktopSessionContextMenuAction | null>
}

declare global {
  interface Window {
    vestryDesktop?: VestryDesktopApi
  }
}

export {}
