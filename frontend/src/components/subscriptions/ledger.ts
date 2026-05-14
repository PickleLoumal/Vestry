import { useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { useMemo } from 'react'

/**
 * Subscription ↔ Ledger linkage (frontend-only heuristic).
 *
 * Backend auto-post writes transactions with `entry_kind === "subscription_charge"`.
 * Until the API exposes `external_ref` or a `subscription_id` filter, we combine that
 * journal marker with account/currency/name matching client-side.
 */

export interface LinkedCharge {
  /** Underlying transaction. */
  transaction: TransactionResponse
  /** Charged amount in the subscription's currency (positive number). */
  amount: number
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
  /** Sum of charges across the entire matched window. */
  paidLifetime: number
  /** Detected price drift on the most recent charge: 'none' | 'minor' (<5%) | 'major' (>=5%). */
  driftLevel: 'none' | 'minor' | 'major'
  /** Days since the most recent matched charge (Infinity if none). */
  daysSinceLastCharge: number
}

const SUBSCRIPTION_DESCRIPTION_PREFIX = 'Subscription:'
const SUBSCRIPTION_CHARGE_ENTRY_KIND = 'subscription_charge'

/**
 * Predicate: does this transaction look like a charge for this subscription?
 *
 * Match rules (all must hold):
 *   1. `entry_kind === "subscription_charge"`
 *   2. `source_account_id === subscription.account_id`
 *   3. `currency === subscription.currency`
 *   4. `description` is the subscription name, or uses the legacy `"Subscription: {name}"` prefix
 *
 * This catches every transaction created by `application/services/recurring_journal.py::build_subscription_charge_payload`.
 */
function matchesSubscription(tx: TransactionResponse, subscription: SubscriptionResponse): boolean {
  if (tx.source_account_id !== subscription.account_id) return false
  if (tx.currency !== subscription.currency) return false
  if (!tx.description) return false
  if (tx.entry_kind !== SUBSCRIPTION_CHARGE_ENTRY_KIND) return false
  const description = tx.description.trim().toLowerCase()
  const expectedName = subscription.name.trim().toLowerCase()
  const legacyExpected = `${SUBSCRIPTION_DESCRIPTION_PREFIX} ${subscription.name}`
    .trim()
    .toLowerCase()
  return description === expectedName || description.startsWith(legacyExpected)
}

function startOfYear(): Date {
  const d = new Date()
  d.setMonth(0, 1)
  d.setHours(0, 0, 0, 0)
  return d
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
  transactions: TransactionResponse[]
): SubscriptionChargeStats {
  const matched = transactions.filter((tx) => matchesSubscription(tx, subscription))

  const charges: LinkedCharge[] = matched
    .map((tx) => {
      const amount = Math.abs(tx.amount)
      const expected = subscription.amount || 0
      const drift = expected > 0 ? amount - expected : 0
      const driftPct = expected > 0 ? drift / expected : 0
      return { transaction: tx, amount, drift, driftPct, date: tx.date }
    })
    .sort((a, b) => b.date.localeCompare(a.date))

  const yearStartISO = startOfYear().toISOString().slice(0, 10)
  const paidYearToDate = charges
    .filter((c) => c.date >= yearStartISO)
    .reduce((sum, c) => sum + c.amount, 0)
  const paidLifetime = charges.reduce((sum, c) => sum + c.amount, 0)

  const lastCharge = charges[0] ?? null
  const daysSinceLastCharge = lastCharge
    ? Math.max(
        0,
        Math.round(
          (Date.now() - new Date(`${lastCharge.date}T00:00:00`).getTime()) / (1000 * 60 * 60 * 24)
        )
      )
    : Number.POSITIVE_INFINITY
  const driftLevel = lastCharge ? classifyDrift(lastCharge.driftPct) : 'none'

  return {
    charges,
    lastCharge,
    paidYearToDate,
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
  const { data, isLoading } = useTransactionsList({ limit: 5000 })

  const stats = useMemo<SubscriptionChargeStats | null>(() => {
    if (!subscription) return null
    return computeSubscriptionStats(subscription, data?.transactions ?? [])
  }, [subscription, data])

  return { stats, isLoading }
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

/**
 * Predicate: any auto-posted subscription charge. Legacy prefix support catches
 * historical rows from before subscription charges used plain names.
 */
function looksLikeSubscriptionCharge(tx: TransactionResponse): boolean {
  if (tx.entry_kind === SUBSCRIPTION_CHARGE_ENTRY_KIND) return true
  if (!tx.description) return false
  return tx.description.trim().toLowerCase().startsWith('subscription:')
}

function isoMonth(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

function shortMonthLabel(d: Date, currentYear: number): string {
  const m = d.toLocaleString('en-US', { month: 'short' })
  return d.getFullYear() === currentYear ? m : `${m} '${String(d.getFullYear()).slice(-2)}`
}

/**
 * Aggregate subscription-like charges into the last `months` calendar buckets.
 * Uses `amount_base` (ledger reporting currency) when available so cross-currency subscriptions
 * can be summed; falls back to `amount`.
 */
export function computeMonthlyBurnSeries(
  transactions: TransactionResponse[],
  months = 6
): MonthlyBurnPoint[] {
  const now = new Date()
  const currentYear = now.getFullYear()

  const buckets = new Map<string, { amount: number; count: number }>()
  for (let i = months - 1; i >= 0; i -= 1) {
    const d = new Date(now.getFullYear(), now.getMonth() - i, 1)
    buckets.set(isoMonth(d), { amount: 0, count: 0 })
  }

  for (const tx of transactions) {
    if (!looksLikeSubscriptionCharge(tx)) continue
    if (!tx.date) continue
    const d = new Date(`${tx.date}T00:00:00`)
    if (Number.isNaN(d.getTime())) continue
    const key = isoMonth(d)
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
    const [yyyy, mm] = month.split('-').map(Number)
    const d = new Date(yyyy, (mm ?? 1) - 1, 1)
    return {
      month,
      label: shortMonthLabel(d, currentYear),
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
  const { data, isLoading } = useTransactionsList({ limit: 5000 })
  const series = useMemo(
    () => computeMonthlyBurnSeries(data?.transactions ?? [], months),
    [data, months]
  )
  return { series, isLoading }
}
