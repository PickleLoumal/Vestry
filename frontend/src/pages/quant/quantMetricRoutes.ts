import type { Period } from '@/components/transactions/PeriodSelector'
import type { WealthTrendMetric } from './OverviewWealthSpendPanel'

export const QUANT_METRIC_ROUTES = {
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

export type QuantMetricRouteKey = keyof typeof QUANT_METRIC_ROUTES

export function isQuantMetricRouteKey(value: string | undefined): value is QuantMetricRouteKey {
  return value != null && value in QUANT_METRIC_ROUTES
}

export function buildQuantMetricHref({
  route,
  period,
  startDate,
  endDate,
}: {
  route: QuantMetricRouteKey
  period: Period
  startDate?: string
  endDate?: string
}): string {
  const search = new URLSearchParams({ period })
  if (period === 'custom' && startDate && endDate) {
    search.set('start', startDate)
    search.set('end', endDate)
  }
  return `/quant/${route}?${search.toString()}`
}
