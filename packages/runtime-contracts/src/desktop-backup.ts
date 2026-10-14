export const DESKTOP_BACKUP_STAGES = [
  'choosing-file', 'verifying', 'confirming', 'snapshot', 'encrypting',
  'stopping', 'safety-snapshot', 'restoring-databases', 'restoring-files',
  'rolling-back', 'restarting', 'reloading',
] as const

export type DesktopBackupStage = (typeof DESKTOP_BACKUP_STAGES)[number]
export type DesktopBackupMode = 'export' | 'restore'

export type DesktopBackupStatus = { phase: 'idle'; sequence: number } | {
  phase: 'running' | 'completed' | 'failed' | 'cancelled'
  sequence: number
  operationId: string
  mode: DesktopBackupMode
  stage: DesktopBackupStage
  filename?: string
  error?: string
}

export interface DesktopBackupResult {
  status: 'saved' | 'restored' | 'cancelled' | 'failed'
  filename?: string
}
