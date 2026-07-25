export interface DesktopNavigationState {
  canGoBack: boolean
  canGoForward: boolean
}

export const DESKTOP_NAVIGATION_CHANNELS = {
  getState: 'navigation:history-get-state',
  goBack: 'navigation:history-back',
  goForward: 'navigation:history-forward',
  stateChanged: 'navigation:history-state-changed',
} as const

export interface NavigationHistoryLike {
  canGoToOffset(offset: number): boolean
  getActiveIndex(): number
  getEntryAtIndex(index: number): { url: string } | null
  goBack(): void
  goForward(): void
}

type AppUrlPredicate = (url: string) => boolean

function canNavigateWithinApp(
  history: NavigationHistoryLike,
  offset: -1 | 1,
  isAppUrl: AppUrlPredicate
): boolean {
  if (!history.canGoToOffset(offset)) return false

  const targetEntry = history.getEntryAtIndex(history.getActiveIndex() + offset)
  return targetEntry !== null && isAppUrl(targetEntry.url)
}

export function getDesktopNavigationState(
  history: NavigationHistoryLike,
  isAppUrl: AppUrlPredicate
): DesktopNavigationState {
  return {
    canGoBack: canNavigateWithinApp(history, -1, isAppUrl),
    canGoForward: canNavigateWithinApp(history, 1, isAppUrl),
  }
}

export function goBackWithinApp(
  history: NavigationHistoryLike,
  isAppUrl: AppUrlPredicate
): boolean {
  if (!canNavigateWithinApp(history, -1, isAppUrl)) return false
  history.goBack()
  return true
}

export function goForwardWithinApp(
  history: NavigationHistoryLike,
  isAppUrl: AppUrlPredicate
): boolean {
  if (!canNavigateWithinApp(history, 1, isAppUrl)) return false
  history.goForward()
  return true
}
