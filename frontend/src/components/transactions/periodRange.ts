import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import type { Period } from './PeriodSelector'

/**
 * Shared period → date-range math for the Transactions journal and the
 * Overview page (both use the same PeriodSelector chrome).
 */

/** Prefer daily overview/chart points when the page range is this short or less. */
export const DAILY_TREND_MAX_DAYS = 45

/**
 * Format a Date object to YYYY-MM-DD string in LOCAL timezone.
 * Prefer getLocalDateKey(..., profileTimezone) for "today" boundaries.
 */
export function formatLocalDate(date: Date): string {
  const year = date.getFullYear()
  const month = (date.getMonth() + 1).toString().padStart(2, '0')
  const day = date.getDate().toString().padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function parseLocalYmd(ymd: string): Date {
  const [y, m, d] = ymd.split('-').map((x) => Number.parseInt(x, 10))
  return new Date(y, m - 1, d)
}

export function addCalendarDays(d: Date, days: number): Date {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate())
  x.setDate(x.getDate() + days)
  return x
}

/** Shift by calendar months; clamps day overflow (e.g. Mar 31 → Feb 28). */
export function addCalendarMonths(d: Date, months: number): Date {
  const year = d.getFullYear()
  const month = d.getMonth() + months
  const day = d.getDate()
  const endOfTargetMonth = new Date(year, month + 1, 0).getDate()
  return new Date(year, month, Math.min(day, endOfTargetMonth))
}

/** Resolved YYYY-MM-DD bounds for a preset period; `custom` is state-owned. */
export function getPeriodDates(
  period: Period,
  timeZone: string
): { start: string; end: string } | null {
  const todayKey = getLocalDateKey(new Date(), timeZone)
  const now = dateFromLocalDateKey(todayKey)
  const end = todayKey

  switch (period) {
    case '3m':
      return { start: formatLocalDate(addCalendarMonths(now, -3)), end }
    case '6m':
      return { start: formatLocalDate(addCalendarMonths(now, -6)), end }
    case '30d':
      return { start: formatLocalDate(addCalendarDays(now, -29)), end }
    case 'mtd':
      return { start: formatLocalDate(new Date(now.getFullYear(), now.getMonth(), 1)), end }
    case 'last_month': {
      const firstOfThisMonth = new Date(now.getFullYear(), now.getMonth(), 1)
      const lastOfPrevMonth = addCalendarDays(firstOfThisMonth, -1)
      const firstOfPrevMonth = new Date(
        lastOfPrevMonth.getFullYear(),
        lastOfPrevMonth.getMonth(),
        1
      )
      return {
        start: formatLocalDate(firstOfPrevMonth),
        end: formatLocalDate(lastOfPrevMonth),
      }
    }
    case 'ytd':
      return { start: formatLocalDate(new Date(now.getFullYear(), 0, 1)), end }
    case 'custom':
      return null // Handled by state
    default:
      return null
  }
}

/** Prior window for period-over-period / range-over-range comparison. */
export function getComparisonSummaryParams(
  startDate: string | undefined,
  endDate: string | undefined
): { startDate: string; endDate: string } | null {
  if (!startDate || !endDate) return null
  const start = parseLocalYmd(startDate)
  const end = parseLocalYmd(endDate)
  const msPerDay = 24 * 60 * 60 * 1000
  const daySpan = Math.round((end.getTime() - start.getTime()) / msPerDay) + 1
  const previousEnd = addCalendarDays(start, -1)
  const previousStart = addCalendarDays(previousEnd, -(daySpan - 1))
  return {
    startDate: formatLocalDate(previousStart),
    endDate: formatLocalDate(previousEnd),
  }
}

export function daySpanInclusive(startDate: string, endDate: string): number {
  const start = parseLocalYmd(startDate)
  const end = parseLocalYmd(endDate)
  const msPerDay = 24 * 60 * 60 * 1000
  return Math.round((end.getTime() - start.getTime()) / msPerDay) + 1
}

export function rollingMonthDates(timezone: string): { start: string; end: string } {
  const end = getLocalDateKey(new Date(), timezone)
  const [year, month, day] = end.split('-').map(Number)
  const endDate = new Date(year, month - 1, day)
  return { start: formatLocalDate(addCalendarMonths(endDate, -1)), end }
}
