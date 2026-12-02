import type { Period } from '@/components/transactions/PeriodSelector'
import type { WealthTrendMetric } from './OverviewWealthSpendPanel'

export const OVERVIEW_METRIC_ROUTES = {
  'net-worth': {
    metric: 'net_worth',
    label: 'Net wealth',
  },
  cash: {
    metric: 'cash',
    label: 'Cash',
  },
  income: {
    metric: 'income',
    label: 'Income',
  },
  expenses: {
    metric: 'expense',
    label: 'Expenses',
  },
} as const satisfies Record<
  string,
  {
    metric: WealthTrendMetric
    label: string
  }
>

export type OverviewMetricRouteKey = keyof typeof OVERVIEW_METRIC_ROUTES

export function isOverviewMetricRouteKey(value: string | undefined): value is OverviewMetricRouteKey {
  return value != null && value in OVERVIEW_METRIC_ROUTES
}

export function buildOverviewMetricHref({
  route,
  period,
  startDate,
  endDate,
}: {
  route: OverviewMetricRouteKey
  period: Period
  startDate?: string
  endDate?: string
}): string {
  const search = new URLSearchParams({ period })
  if (period === 'custom' && startDate && endDate) {
    search.set('start', startDate)
    search.set('end', endDate)
  }
  return `/overview/${route}?${search.toString()}`
}
