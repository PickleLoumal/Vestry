import { PERIOD_PRESET_OPTIONS } from '@/components/transactions/PeriodSelector'
import { prefetchOverviewRangeData } from '@/components/transactions/api'
import { getPeriodDates } from '@/components/transactions/periodRange'
import type { QueryClient } from '@tanstack/react-query'

/** Give current, observed reads priority over inactive preset warming. */
async function waitForForegroundReads(client: QueryClient, signal?: AbortSignal) {
  const pending = () => client.isFetching({
    predicate: query => query.isActive() && query.meta?.startupCritical !== false,
  }) > 0
  if (!pending() || signal?.aborted) return
  await new Promise<void>(resolve => {
    const finish = () => {
      unsubscribe()
      signal?.removeEventListener('abort', finish)
      resolve()
    }
    const unsubscribe = client.getQueryCache().subscribe(() => {
      if (!pending()) finish()
    })
    signal?.addEventListener('abort', finish, { once: true })
  })
}

export async function prefetchOverviewPresetData(
  queryClient: QueryClient,
  timezone: string,
  recentActivityLimit: number,
  signal?: AbortSignal
) {
  for (const option of PERIOD_PRESET_OPTIONS) {
    if (signal?.aborted) return
    // Yield between presets as well as before the first one, so navigation and
    // the visible page can take the next frame even when earlier reads are warm.
    await new Promise<void>((resolve) => {
      if (typeof window !== 'undefined' && window.requestIdleCallback)
        window.requestIdleCallback(() => resolve(), { timeout: 1_500 })
      else setTimeout(resolve, 0)
    })
    if (signal?.aborted) return
    await waitForForegroundReads(queryClient, signal)
    if (signal?.aborted) return
    const range = getPeriodDates(option.value, timezone)
    if (!range) continue
    await prefetchOverviewRangeData(queryClient, {
      startDate: range.start,
      endDate: range.end,
      recentActivityLimit,
    })
  }
}
