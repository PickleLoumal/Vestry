/**
 * Bridge exposed by the Electron preload script (desktop/src/preload.ts).
 * Present only when the app runs inside the Vestry desktop shell —
 * always feature-detect via `window.vestryDesktop`.
 */

export interface DesktopBackendStatus {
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

export interface VestryDesktopApi {
  getAppInfo(): Promise<{
    version: string
    platform: string
    architecture: string
    packaged: boolean
    feedback: { enabled: boolean; maxQueuedItems: number; queueTtlDays: number }
  }>
  getTelemetryPreferences(): Promise<{ crashReports: boolean; consentGranted: boolean }>
  setTelemetryPreferences(preferences: {
    crashReports: boolean
    consentGranted: boolean
  }): Promise<void>
  onReportProblem(callback: () => void): () => void
  getBackendStatus(): Promise<DesktopBackendStatus | null>
  restartBackend(): Promise<DesktopBackendStatus | null>
  onBackendEvent(callback: (status: DesktopBackendStatus) => void): () => void
  getSecretsStatus(): Promise<Record<string, boolean>>
  setSecret(name: string, value: string): Promise<Record<string, boolean>>
  clearSecret(name: string): Promise<Record<string, boolean>>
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
