export type DesktopUpdateChannel = 'stable' | 'beta'

export interface DesktopUpdatePreferences {
  autoCheck: boolean
  autoDownload: boolean
  channel: DesktopUpdateChannel
}

export interface DesktopUpdateSettings extends DesktopUpdatePreferences {
  supported: boolean
  unavailableReason?: 'development' | 'disabled' | 'initialization-failed'
}
