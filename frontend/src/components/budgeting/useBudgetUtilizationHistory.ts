import { getLocalDateKey, getLocalMonthKey } from '@/hooks/useLocalDateKey'
import { type BudgetHistoryPoint, useBudgetHistory } from '@/shared/api/budgetPlan'
import { useMemo } from 'react'

/** Default total backfill when a history month has no saved plan. */
export const NO_PLAN_BUDGET_AMOUNT = 20_000

export type BudgetUtilizationMonthPoint = {
  month: string
  shortLabel: string
  longLabel: string
  availability: 'available' | 'unavailable' | 'error' | 'loading'
  /** True when spend is real but total came from assume_total backfill. */
  budgetAssumed: boolean
  utilizationPct: number | null
  spent: number | null
  comparableSpent?: number | null
  comparableAsOfDate?: string | null
  totalAmount: number | null
  currency: string | null
  isCurrentMonth: boolean
  isComplete: boolean
}

export type BudgetHistoryRange = {
  startDate: string
  endDate: string
  startMonth: string
  endMonth: string
}

function shiftMonthKey(monthValue: string, deltaMonths: number): string {
  const [yearString, monthString] = monthValue.split('-')
  const year = Number.parseInt(yearString, 10)
  const month = Number.parseInt(monthString, 10)
  const date = new Date(year, month - 1 + deltaMonths, 1)
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
}

function lastDayOfMonthKey(monthValue: string): string {
  const [yearString, monthString] = monthValue.split('-')
  const year = Number.parseInt(yearString, 10)
  const month = Number.parseInt(monthString, 10)
  const last = new Date(year, month, 0)
  return `${last.getFullYear()}-${String(last.getMonth() + 1).padStart(2, '0')}-${String(last.getDate()).padStart(2, '0')}`
}

/** Cap as-of at today so in-progress months stay MTD; completed months use month end. */
export function asOfDateForBudgetMonth(monthValue: string, todayKey: string): string {
  const currentMonth = todayKey.slice(0, 7)
  if (monthValue > currentMonth) return todayKey
  if (monthValue === currentMonth) return todayKey
  return lastDayOfMonthKey(monthValue)
}

/**
 * Expand a date selection to the monthly buckets queried by budget history.
 * The active month remains MTD; completed end months display their month end.
 */
export function normalizeBudgetHistoryRange(
  startDate: string,
  endDate: string,
  todayKey: string
): BudgetHistoryRange | null {
  const startMonth = startDate.slice(0, 7)
  const requestedEndMonth = endDate.slice(0, 7)
  const currentMonth = todayKey.slice(0, 7)
  if (
    !/^\d{4}-\d{2}$/.test(startMonth) ||
    !/^\d{4}-\d{2}$/.test(requestedEndMonth) ||
    !/^\d{4}-\d{2}$/.test(currentMonth)
  ) {
    return null
  }

  const endMonth = requestedEndMonth > currentMonth ? currentMonth : requestedEndMonth
  if (startMonth > endMonth) return null

  return {
    startDate: `${startMonth}-01`,
    endDate: endMonth === currentMonth ? todayKey : lastDayOfMonthKey(endMonth),
    startMonth,
    endMonth,
  }
}

/** Inclusive calendar months from startDate through endDate (YYYY-MM-DD). */
export function buildHistoryMonthKeysFromRange(startDate: string, endDate: string): string[] {
  const startMonth = startDate.slice(0, 7)
  const endMonth = endDate.slice(0, 7)
  if (!/^\d{4}-\d{2}$/.test(startMonth) || !/^\d{4}-\d{2}$/.test(endMonth)) return []
  if (startMonth > endMonth) return []

  const keys: string[] = []
  let cursor = startMonth
  while (cursor <= endMonth) {
    keys.push(cursor)
    cursor = shiftMonthKey(cursor, 1)
    // Safety for malformed loops.
    if (keys.length > 120) break
  }
  return keys
}

function shortMonthLabel(monthValue: string): string {
  const [yearString, monthString] = monthValue.split('-')
  const date = new Date(Number(yearString), Number(monthString) - 1, 1)
  return new Intl.DateTimeFormat('en-US', { month: 'short' }).format(date)
}

function longMonthLabel(monthValue: string): string {
  const [yearString, monthString] = monthValue.split('-')
  const date = new Date(Number(yearString), Number(monthString) - 1, 1)
  return new Intl.DateTimeFormat('en-US', { month: 'short', year: 'numeric' }).format(date)
}

function pointFromResult(
  month: string,
  currentMonth: string,
  result: BudgetHistoryPoint | undefined,
  status: 'pending' | 'error' | 'success',
  categoryId?: string
): BudgetUtilizationMonthPoint {
  const base = {
    month,
    shortLabel: shortMonthLabel(month),
    longLabel: longMonthLabel(month),
    isCurrentMonth: month === currentMonth,
    isComplete: false,
    budgetAssumed: false,
    comparableSpent: null,
    comparableAsOfDate: null,
  }
  if (status === 'pending') {
    return {
      ...base,
      availability: 'loading',
      utilizationPct: null,
      spent: null,
      totalAmount: null,
      currency: null,
    }
  }
  if (status === 'error') {
    return {
      ...base,
      availability: 'error',
      utilizationPct: null,
      spent: null,
      totalAmount: null,
      currency: null,
    }
  }
  if (result == null) {
    return {
      ...base,
      availability: 'unavailable',
      utilizationPct: null,
      spent: null,
      totalAmount: null,
      currency: null,
    }
  }
  const category = result.categories?.find((item) => item.category_id === categoryId)
  const categorySpent = result.categories == null ? null : (category?.spent ?? 0)
  const categoryComparable = result.categories == null ? null : (category?.comparable_spent ?? 0)
  return {
    ...base,
    availability: 'available',
    budgetAssumed: !categoryId && result.source_type === 'assumed',
    utilizationPct: categoryId ? null : result.utilization_pct,
    spent: categoryId ? categorySpent : result.spent,
    comparableSpent: categoryId ? categoryComparable : (result.comparable_spent ?? null),
    comparableAsOfDate: result.comparable_as_of_date ?? null,
    totalAmount: categoryId ? null : result.total_amount,
    currency: result.currency,
    isCurrentMonth: result.period_state === 'current',
    isComplete: result.period_state === 'complete',
  }
}

export function useBudgetUtilizationHistory({
  timezone,
  startDate,
  endDate,
  categoryId,
}: {
  timezone: string
  startDate: string
  endDate: string
  categoryId?: string
}) {
  const todayKey = getLocalDateKey(new Date(), timezone)
  const currentMonth = getLocalMonthKey(new Date(), timezone)
  const range = useMemo(
    () => normalizeBudgetHistoryRange(startDate, endDate, todayKey),
    [endDate, startDate, todayKey]
  )
  const monthKeys = useMemo(
    () =>
      range ? buildHistoryMonthKeysFromRange(`${range.startMonth}-01`, `${range.endMonth}-01`) : [],
    [range]
  )

  const query = useBudgetHistory({
    startMonth: range?.startMonth ?? '',
    endMonth: range?.endMonth ?? '',
    asOfDate: todayKey,
    assumeTotal: NO_PLAN_BUDGET_AMOUNT,
    enabled: range != null,
  })

  const points = useMemo(() => {
    const resultByMonth = new Map(query.data?.points.map((point) => [point.month, point]) ?? [])
    const status =
      query.isPending && query.data == null ? 'pending' : query.isError ? 'error' : 'success'
    return monthKeys.map((month) =>
      pointFromResult(month, currentMonth, resultByMonth.get(month), status, categoryId)
    )
  }, [currentMonth, monthKeys, query.data, query.isError, query.isPending, categoryId])

  const isLoading = range != null && query.isPending && query.data == null
  const isError = range != null && query.isError

  const plannedPoints = points.filter((point) => point.availability === 'available')
  const completedPlannedPoints = plannedPoints.filter((point) => point.isComplete)
  const averageUtilizationPct =
    completedPlannedPoints.length > 0
      ? completedPlannedPoints.reduce((sum, point) => sum + (point.utilizationPct ?? 0), 0) /
        completedPlannedPoints.length
      : null
  const spendingPoints = completedPlannedPoints.filter((point) => point.spent != null)
  const averageSpent =
    spendingPoints.length > 0
      ? spendingPoints.reduce((sum, point) => sum + (point.spent ?? 0), 0) / spendingPoints.length
      : null
  const recentSpending = spendingPoints
    .filter((point) => point.month >= shiftMonthKey(currentMonth, -6) && point.month < currentMonth)
    .map((point) => point.spent as number)
    .sort((a, b) => a - b)
  const middle = Math.floor(recentSpending.length / 2)
  const medianSpent =
    recentSpending.length === 0
      ? null
      : recentSpending.length % 2 === 0
        ? (recentSpending[middle - 1] + recentSpending[middle]) / 2
        : recentSpending[middle]
  const overCount = plannedPoints.filter(
    (point) => point.utilizationPct != null && point.utilizationPct > 100
  ).length

  return {
    currentMonth,
    todayKey,
    range,
    monthKeys,
    points,
    isLoading,
    isError,
    plannedCount: plannedPoints.length,
    averageUtilizationPct,
    averageSpent,
    medianSpent,
    overCount,
  }
}
