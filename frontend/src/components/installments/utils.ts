import type { InstallmentResponse } from '@/shared/api/generated/model'

/* ─────────────────────── frequency / labels ─────────────────────── */

export const FREQUENCY_LABEL: Record<string, string> = {
  weekly: 'Weekly',
  monthly: 'Monthly',
  yearly: 'Yearly',
}

export const FREQUENCY_SHORT: Record<string, string> = {
  weekly: 'WK',
  monthly: 'MO',
  yearly: 'YR',
}

export const FREQUENCY_ORDER = ['monthly', 'yearly', 'weekly'] as const

/* ─────────────────────── currency / money ─────────────────────── */

const CURRENCY_SYMBOL: Record<string, string> = {
  HKD: 'HK$',
  USD: 'US$',
  CNY: '¥',
  JPY: '¥',
  EUR: '€',
  GBP: '£',
}

export function getCurrencySymbol(code: string): string {
  return CURRENCY_SYMBOL[code] ?? code
}

export function formatMoney(amount: number, currency: string, decimals = 0): string {
  const symbol = getCurrencySymbol(currency)
  const fixed = amount.toFixed(decimals)
  const grouped = fixed.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return `${symbol} ${grouped}`
}

/* ─────────────────────── cadence math ─────────────────────── */

export function getFrequency(installment: InstallmentResponse): string {
  return installment.frequency ?? 'monthly'
}

/** Per-period amount expressed as monthly equivalent. */
export function normalizeMonthlyAmount(installment: InstallmentResponse): number {
  const amount = installment.installment_amount
  switch (getFrequency(installment)) {
    case 'weekly':
      return amount * (52 / 12)
    case 'yearly':
      return amount / 12
    default:
      return amount
  }
}

/** Remaining periods (never negative). */
export function remainingPeriods(installment: InstallmentResponse): number {
  return Math.max(installment.installments_total - installment.installments_paid, 0)
}

/** Outstanding face-value cash to be paid (per-period × remaining). */
export function outstandingAmount(installment: InstallmentResponse): number {
  return remainingPeriods(installment) * installment.installment_amount
}

export function getProgressPercent(installment: InstallmentResponse): number {
  if (installment.installments_total <= 0) return 0
  return Math.min(100, (installment.installments_paid / installment.installments_total) * 100)
}

/* ─────────────────────── date helpers ─────────────────────── */

export function startOfDay(date: Date): Date {
  const next = new Date(date)
  next.setHours(0, 0, 0, 0)
  return next
}

export function daysUntil(targetISO?: string | null): number {
  if (!targetISO) return Number.POSITIVE_INFINITY
  const today = startOfDay(new Date())
  const target = startOfDay(new Date(`${targetISO}T00:00:00`))
  const diffMs = target.getTime() - today.getTime()
  return Math.round(diffMs / (1000 * 60 * 60 * 24))
}

export function formatDateLabel(iso?: string | null): string {
  if (!iso) return '—'
  const parsed = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return iso
  return new Intl.DateTimeFormat('en-HK', {
    month: 'short',
    day: 'numeric',
  }).format(parsed)
}

export function getDueText(daysUntilBilling: number, dateLabel: string): string {
  if (!Number.isFinite(daysUntilBilling)) return '—'
  if (daysUntilBilling < 0) return `Overdue · ${Math.abs(daysUntilBilling)}d`
  if (daysUntilBilling === 0) return 'Due today'
  if (daysUntilBilling === 1) return 'Due tomorrow'
  return `${dateLabel} · ${daysUntilBilling}d`
}

export type DueState = 'overdue' | 'today' | 'soon' | 'normal' | 'unknown'

export function classifyDue(daysUntilBilling: number): DueState {
  if (!Number.isFinite(daysUntilBilling)) return 'unknown'
  if (daysUntilBilling < 0) return 'overdue'
  if (daysUntilBilling === 0) return 'today'
  if (daysUntilBilling <= 7) return 'soon'
  return 'normal'
}

/* ─────────────────────── monogram / brand tone ─────────────────────── */

/** Stable monogram from a plan name. */
export function getMonogram(name: string): string {
  const cleaned = name.replace(/[^A-Za-z0-9\u4e00-\u9fff\s]/g, '').trim()
  if (!cleaned) return '#'

  const words = cleaned.split(/\s+/).filter(Boolean)
  if (words.length === 0) return '#'

  if (words.length === 1) {
    return words[0].slice(0, 2).toUpperCase()
  }
  return (words[0][0] + words[1][0]).toUpperCase()
}

/** Deterministic muted brand color for a plan name. */
export function getBrandTone(name: string): { bg: string; ink: string; ring: string } {
  let hash = 0
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0
  }
  const hue = hash % 360
  return {
    bg: `hsl(${hue} 22% 94%)`,
    ink: `hsl(${hue} 28% 28%)`,
    ring: `hsl(${hue} 30% 86%)`,
  }
}

/* ─────────────────────── payoff projection ─────────────────────── */

export interface PayoffPoint {
  /** ISO month label `YYYY-MM`. */
  month: string
  /** Compact display label like `Apr` (current year) or `Apr '25` (prior years). */
  label: string
  /** Sum of installment cash projected to clear that month (face value, mixed currencies). */
  amount: number
  /** Number of distinct charges due that month. */
  count: number
}

function isoMonth(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

function shortMonthLabel(d: Date, currentYear: number): string {
  const m = d.toLocaleString('en-US', { month: 'short' })
  return d.getFullYear() === currentYear ? m : `${m} '${String(d.getFullYear()).slice(-2)}`
}

/**
 * Project upcoming installment cash flows over the next `months` calendar buckets,
 * starting at the current month. For each active plan, walk forward from `next_due_date`
 * by frequency for the remaining periods and bucket each charge into its month.
 *
 * Notes:
 * - Mixes currencies at face value (no FX) — same trade-off as the subscriptions chart.
 * - Skips inactive plans and plans without a `next_due_date`.
 */
export function computePayoffSchedule(
  installments: InstallmentResponse[],
  months = 12
): PayoffPoint[] {
  const now = new Date()
  const currentYear = now.getFullYear()

  const buckets = new Map<string, { amount: number; count: number }>()
  for (let i = 0; i < months; i += 1) {
    const d = new Date(now.getFullYear(), now.getMonth() + i, 1)
    buckets.set(isoMonth(d), { amount: 0, count: 0 })
  }

  for (const plan of installments) {
    const status = plan.status ?? 'active'
    if (status !== 'active') continue
    if (!plan.next_due_date) continue

    const remaining = remainingPeriods(plan)
    if (remaining <= 0) continue

    const freq = getFrequency(plan)
    const cursor = new Date(`${plan.next_due_date}T00:00:00`)
    if (Number.isNaN(cursor.getTime())) continue

    for (let i = 0; i < remaining; i += 1) {
      const key = isoMonth(cursor)
      const bucket = buckets.get(key)
      if (bucket) {
        bucket.amount += plan.installment_amount
        bucket.count += 1
      }
      // Step forward by frequency
      if (freq === 'weekly') {
        cursor.setDate(cursor.getDate() + 7)
      } else if (freq === 'yearly') {
        cursor.setFullYear(cursor.getFullYear() + 1)
      } else {
        cursor.setMonth(cursor.getMonth() + 1)
      }
      // Bail out if we've stepped past the chart window — no point projecting further
      if (cursor.getTime() > new Date(now.getFullYear(), now.getMonth() + months, 1).getTime()) {
        break
      }
    }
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

/* ─────────────────────── upcoming-window helpers ─────────────────────── */

export interface UpcomingInstallment {
  installment: InstallmentResponse
  daysFromToday: number
}

export function collectDueWithin(
  installments: InstallmentResponse[],
  windowDays = 7
): UpcomingInstallment[] {
  const result: UpcomingInstallment[] = []
  for (const plan of installments) {
    const status = plan.status ?? 'active'
    if (status !== 'active') continue
    if (!plan.next_due_date) continue
    const days = daysUntil(plan.next_due_date)
    if (!Number.isFinite(days)) continue
    if (days >= 0 && days <= windowDays) {
      result.push({ installment: plan, daysFromToday: days })
    }
  }
  return result.sort((a, b) => a.daysFromToday - b.daysFromToday)
}
