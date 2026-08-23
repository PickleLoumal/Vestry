import { PERIOD_PRESET_OPTIONS } from '@/components/transactions/PeriodSelector'
import { prefetchOverviewRangeData } from '@/components/transactions/api'
import { getPeriodDates } from '@/components/transactions/periodRange'
import type { QueryClient } from '@tanstack/react-query'

export async function prefetchOverviewPresetData(
  queryClient: QueryClient,
  timezone: string,
  recentActivityLimit: number,
  shouldContinue: () => boolean = () => true
) {
  for (const option of PERIOD_PRESET_OPTIONS) {
    if (!shouldContinue()) return
    const range = getPeriodDates(option.value, timezone)
    if (!range) continue
    await prefetchOverviewRangeData(queryClient, {
      startDate: range.start,
      endDate: range.end,
      recentActivityLimit,
    })
  }
}
