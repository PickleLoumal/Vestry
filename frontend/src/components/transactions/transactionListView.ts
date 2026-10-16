import type { Period } from './PeriodSelector'
import type { TransactionFilterOperator } from './api'
import { daySpanInclusive, getPeriodDates } from './periodRange'

export type TransactionDateRange = { start: string; end: string }

export function readTransactionDateRange(
  params: URLSearchParams
): TransactionDateRange | undefined {
  const start = params.get('start_date') ?? ''
  const end = params.get('end_date') ?? ''
  const valid = (value: string) => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
    const date = new Date(`${value}T00:00:00Z`)
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
  }
  return valid(start) && valid(end) && start <= end ? { start, end } : undefined
}

export function normalizedSearchParamValues(searchParams: URLSearchParams, key: string): string[] {
  const seen = new Set<string>()
  return searchParams.getAll(key).flatMap((raw) => {
    const value = raw.trim()
    if (!value || value.toLowerCase() === 'all' || seen.has(value)) return []
    seen.add(value)
    return [value]
  })
}

export function readFilterOperator(
  searchParams: URLSearchParams,
  key: 'tag_operator' | 'category_operator'
): TransactionFilterOperator {
  return searchParams.get(key) === 'not' ? 'not' : 'any'
}

export function transactionListView({
  period,
  timezone,
  customStartDate = '',
  customEndDate = '',
  accountId = null,
  tags = [],
  categoryIds = [],
  tagOperator = 'any',
  categoryOperator = 'any',
}: {
  period: Period
  timezone: string
  customStartDate?: string
  customEndDate?: string
  accountId?: string | null
  tags?: string[]
  categoryIds?: string[]
  tagOperator?: TransactionFilterOperator
  categoryOperator?: TransactionFilterOperator
}) {
  const dates = getPeriodDates(period, timezone)
  const startDate = period === 'custom' ? customStartDate : dates?.start
  const endDate = period === 'custom' ? customEndDate : dates?.end
  const short =
    period !== 'custom' || !startDate || !endDate || daySpanInclusive(startDate, endDate) <= 62
  return {
    startDate,
    endDate,
    isShortPeriod: short,
    limit: short ? 500 : 100,
    filterKey: JSON.stringify([
      period,
      startDate,
      endDate,
      tags,
      categoryIds,
      accountId,
      tagOperator,
      categoryOperator,
    ]),
    summaryParams: {
      accountId: accountId || undefined,
      startDate: startDate || undefined,
      endDate: endDate || undefined,
      tag: tags,
      categoryId: categoryIds,
      tagOperator,
      categoryOperator,
    },
  }
}
