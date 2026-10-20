export type DesktopUpdateState =
  | { phase: 'idle' | 'checking' }
  | { phase: 'available'; version: string }
  | {
      phase: 'downloading'
      version: string
      percent: number
      transferred: number
      total: number
      bytesPerSecond: number
    }
  | { phase: 'staging' | 'ready' | 'draining' | 'handing-off'; version: string }
  | { phase: 'failed' }

export type DesktopUpdateStatus = DesktopUpdateState & { sequence: number }

function boundedNonNegative(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? Math.max(0, value) : 0
}

export function downloadingUpdateState(
  version: string,
  progress: {
    percent?: unknown
    transferred?: unknown
    total?: unknown
    bytesPerSecond?: unknown
  }
): DesktopUpdateState {
  return {
    phase: 'downloading',
    version,
    percent: Math.min(100, boundedNonNegative(progress.percent)),
    transferred: boundedNonNegative(progress.transferred),
    total: boundedNonNegative(progress.total),
    bytesPerSecond: boundedNonNegative(progress.bytesPerSecond),
  }
}
