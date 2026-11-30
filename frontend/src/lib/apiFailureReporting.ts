import type { DesktopBackendStatus } from '@/types/vestry-desktop'

// The desktop bridge already observes transitions and discards stale snapshots.
export let observedBackendState: DesktopBackendStatus['state'] | undefined
export function setObservedBackendState(state: typeof observedBackendState): void {
  observedBackendState = state
}

// The HTTP client keeps ownership if the same rejection reaches a feature or the global handler.
type ApiFailureReporting = 'expected' | 'reported'
const decisions = new WeakMap<object, ApiFailureReporting>()

export function setApiFailureReporting(error: unknown, decision: ApiFailureReporting): void {
  if (typeof error === 'object' && error !== null) decisions.set(error, decision)
}

export function getApiFailureReporting(error: unknown): ApiFailureReporting | undefined {
  return typeof error === 'object' && error !== null ? decisions.get(error) : undefined
}
