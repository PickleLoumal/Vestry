import { useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import { getLocalDateKey, getLocalMonthKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { readSubscriptionChargeCountsTransactionsSubscriptionChargeCountsGet } from '@/shared/api/generated/endpoints/transactions/transactions'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'

/** Subscription ↔ ledger linkage is the persisted subscription occurrence identity. */

export interface LinkedCharge {
  /** Underlying transaction. */
  transaction: TransactionResponse
  /** Charged amount in the subscription's currency (positive number). */
  amount: number
  /** Currency used for amount and drift. Usually the subscription currency. */
  currency: string
  /** Drift vs the subscription's expected amount. Positive = charged more than expected. */
  drift: number
  /** Drift expressed as a fraction of expected (0.05 = 5% over). */
  driftPct: number
  /** ISO date of the charge. */
  date: string
}

export interface SubscriptionChargeStats {
  /** All matched charges, newest first. */
  charges: LinkedCharge[]
  /** Most recent charge (or null if none). */
  lastCharge: LinkedCharge | null
  /** Sum of charges in the current calendar year. */
  paidYearToDate: number
  /** Number of matched charges in the current calendar year. */
  paidYearCount: number
  /** Sum of charges across the entire matched window. */
  paidLifetime: number
  /** Detected price drift on the most recent charge: 'none' | 'minor' (<5%) | 'major' (>=5%). */
  driftLevel: 'none' | 'minor' | 'major'
  /** Days since the most recent matched charge (Infinity if none). */
  daysSinceLastCharge: number
}

function matchesSubscription(tx: TransactionResponse, subscription: SubscriptionResponse): boolean {
  return tx.subscription_id === subscription.id
}

function chargesThisYear<T extends { date: string }>(
  charges: T[],
  timezone: string,
  now: Date
): T[] {
  const yearStartISO = `${getLocalDateKey(now, timezone).slice(0, 4)}-01-01`
  return charges.filter((charge) => charge.date >= yearStartISO)
}

function hasFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function sameCurrency(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a || !b) return false
  return a.trim().toUpperCase() === b.trim().toUpperCase()
}

function chargeAmountInSubscriptionCurrency(
  tx: TransactionResponse,
  subscription: SubscriptionResponse
): number {
  if (
    sameCurrency(tx.original_currency, subscription.currency) &&
    hasFiniteNumber(tx.original_amount)
  ) {
    return Math.abs(tx.original_amount)
  }

  if (
    sameCurrency(tx.settled_currency, subscription.currency) &&
    hasFiniteNumber(tx.settled_amount)
  ) {
    return Math.abs(tx.settled_amount)
  }

  if (sameCurrency(tx.currency, subscription.currency)) {
    return Math.abs(tx.amount)
  }

  if (tx.subscription_id === subscription.id && subscription.amount > 0) {
    return Math.abs(subscription.amount)
  }

  return Math.abs(tx.amount)
}

function calendarDayOrdinal(dateKey: string): number {
  const [year = 1970, month = 1, day = 1] = dateKey.split('-').map(Number)
  return Math.floor(Date.UTC(year, month - 1, day) / 86_400_000)
}

function classifyDrift(driftPct: number): SubscriptionChargeStats['driftLevel'] {
  const abs = Math.abs(driftPct)
  if (abs < 0.005) return 'none'
  if (abs < 0.05) return 'minor'
  return 'major'
}

/** Pure compute over a transaction list — easy to unit-test, used by the hook below. */
export function computeSubscriptionStats(
  subscription: SubscriptionResponse,
  transactions: TransactionResponse[],
  timezone: string,
  now = new Date()
): SubscriptionChargeStats {
  const matched = transactions.filter((tx) => matchesSubscription(tx, subscription))

  const charges: LinkedCharge[] = matched
    .map((tx) => {
      const amount = chargeAmountInSubscriptionCurrency(tx, subscription)
      const expected = subscription.amount || 0
      const drift = expected > 0 ? amount - expected : 0
      const driftPct = expected > 0 ? drift / expected : 0
      return {
        transaction: tx,
        amount,
        currency: subscription.currency,
        drift,
        driftPct,
        date: tx.date,
      }
    })
    .sort((a, b) => b.date.localeCompare(a.date))

  const todayKey = getLocalDateKey(now, timezone)
  const paidYearCharges = chargesThisYear(charges, timezone, now)
  const paidYearToDate = paidYearCharges.reduce((sum, c) => sum + c.amount, 0)
  const paidLifetime = charges.reduce((sum, c) => sum + c.amount, 0)

  const lastCharge = charges[0] ?? null
  const daysSinceLastCharge = lastCharge
    ? Math.max(0, Math.round(calendarDayOrdinal(todayKey) - calendarDayOrdinal(lastCharge.date)))
    : Number.POSITIVE_INFINITY
  const driftLevel = lastCharge ? classifyDrift(lastCharge.driftPct) : 'none'

  return {
    charges,
    lastCharge,
    paidYearToDate,
    paidYearCount: paidYearCharges.length,
    paidLifetime,
    driftLevel,
    daysSinceLastCharge,
  }
}

/**
 * React hook: returns charge history + drift stats for one subscription.
 *
 * Pulls a wide transaction page (5000 rows = ~13 years of monthly subs) and matches client-side.
 * Mirrors the strategy used by `AccountDetailPage` until the backend exposes a
 * `subscription_id` filter.
 */
export function useSubscriptionChargeStats(subscription: SubscriptionResponse | null | undefined): {
  stats: SubscriptionChargeStats | null
  isLoading: boolean
} {
  const timezone = useProfileTimezone()
  const { data, isLoading } = useTransactionsList({ limit: 5000 })

  const stats = useMemo<SubscriptionChargeStats | null>(() => {
    if (!subscription) return null
    return computeSubscriptionStats(subscription, data?.transactions ?? [], timezone)
  }, [subscription, data, timezone])

  return { stats, isLoading }
}

/** Same recent 500-row window and year boundary as the existing history read. */
export function useSubscriptionYearChargeCounts(enabled = true): Readonly<Record<string, number>> | null {
  const timezone = useProfileTimezone()
  const startDate = `${getLocalDateKey(new Date(), timezone).slice(0, 4)}-01-01`
  const { data, isPending, isError } = useQuery({
    queryKey: ['transactions', 'subscription-charge-counts', startDate, 500],
    enabled,
    queryFn: ({ signal }) => readSubscriptionChargeCountsTransactionsSubscriptionChargeCountsGet(
      { start_date: startDate, transaction_limit: 500 }, { signal }
    ),
    staleTime: 30_000,
  })
  if (!data || isPending || isError) return null
  return data.counts
}

export function useSubscriptionYearChargeCount(subscriptionId: string): number | null {
  const counts = useSubscriptionYearChargeCounts()
  return counts ? counts[subscriptionId] ?? 0 : null
}

/* ────────────────────────── aggregate ledger view ────────────────────────── */

export interface MonthlyBurnPoint {
  /** ISO month label `YYYY-MM`. */
  month: string
  /** Compact display label like `Apr` (current year) or `Apr ’25` (prior years). */
  label: string
  /** Sum of subscription charges in the ledger's reporting currency magnitude that month. */
  amount: number
  /** Number of distinct charges that month. */
  count: number
}

function looksLikeSubscriptionCharge(tx: TransactionResponse): boolean {
  return tx.entry_kind === SUBSCRIPTION_CHARGE_ENTRY_KIND
}

function offsetMonth(monthKey: string, offset: number): string {
  const [year = 1970, month = 1] = monthKey.split('-').map(Number)
  const index = year * 12 + month - 1 + offset
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, '0')}`
}

function shortMonthLabel(monthKey: string, currentYear: number): string {
  const [year = 1970, month = 1] = monthKey.split('-').map(Number)
  const label = new Intl.DateTimeFormat('en-US', { month: 'short', timeZone: 'UTC' }).format(
    new Date(Date.UTC(year, month - 1, 1))
  )
  return year === currentYear ? label : `${label} '${String(year).slice(-2)}`
}

/**
 * Aggregate subscription-like charges into the last `months` calendar buckets.
 * Uses `amount_base` (ledger reporting currency) when available so cross-currency subscriptions
 * can be summed; falls back to `amount`.
 */
export function computeMonthlyBurnSeries(
  transactions: TransactionResponse[],
  timezone: string,
  months = 6,
  now = new Date()
): MonthlyBurnPoint[] {
  const currentMonth = getLocalMonthKey(now, timezone)
  const currentYear = Number(currentMonth.slice(0, 4))

  const buckets = new Map<string, { amount: number; count: number }>()
  for (let i = months - 1; i >= 0; i -= 1) {
    buckets.set(offsetMonth(currentMonth, -i), { amount: 0, count: 0 })
  }

  for (const tx of transactions) {
    if (!looksLikeSubscriptionCharge(tx)) continue
    if (!tx.date) continue
    const key = tx.date.slice(0, 7)
    const bucket = buckets.get(key)
    if (!bucket) continue
    const value =
      typeof tx.amount_base === 'number' && Number.isFinite(tx.amount_base)
        ? Math.abs(tx.amount_base)
        : Math.abs(tx.amount)
    bucket.amount += value
    bucket.count += 1
  }

  return Array.from(buckets.entries()).map(([month, b]) => {
    return {
      month,
      label: shortMonthLabel(month, currentYear),
      amount: b.amount,
      count: b.count,
    }
  })
}

/** React hook wrapper for `computeMonthlyBurnSeries`. */
export function useMonthlyBurnSeries(months = 6): {
  series: MonthlyBurnPoint[]
  isLoading: boolean
} {
  const timezone = useProfileTimezone()
  const { data, isLoading } = useTransactionsList({ limit: 5000 })
  const series = useMemo(
    () => computeMonthlyBurnSeries(data?.transactions ?? [], timezone, months),
    [data, timezone, months]
  )
  return { series, isLoading }
}
