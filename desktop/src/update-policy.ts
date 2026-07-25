export type UpdateChannel = 'beta' | 'stable'

export interface UpdatePolicy {
  feedChannel: 'beta' | 'latest'
  allowPrerelease: boolean
  autoDownload: boolean
  autoInstallOnAppQuit: boolean
  allowDowngrade: boolean
}

export function resolveUpdatePolicy(value: unknown): UpdatePolicy {
  const channel: UpdateChannel = value === 'stable' ? 'stable' : 'beta'
  return {
    feedChannel: channel === 'beta' ? 'beta' : 'latest',
    allowPrerelease: channel === 'beta',
    autoDownload: false,
    autoInstallOnAppQuit: false,
    allowDowngrade: false,
  }
}
