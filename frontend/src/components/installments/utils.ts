import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import type { InstallmentResponse } from '@/shared/api/generated/model'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'

import { currencyMinorUnits, roundCurrencyAmount } from './installmentPolicy'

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

export function formatMoney(amount: number, currency: string, decimals?: number): string {
  const symbol = getCurrencySymbol(currency)
  const fixed = amount.toFixed(decimals ?? currencyMinorUnits(currency))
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
  if (remainingPeriods(installment) === 0) return 0
  return Math.max(
    roundCurrencyAmount(
      installment.total_amount - installment.installments_paid * installment.installment_amount,
      installment.currency
    ),
    0
  )
}

export function bookedAmount(installment: InstallmentResponse): number {
  return Math.max(
    roundCurrencyAmount(
      installment.total_amount - outstandingAmount(installment),
      installment.currency
    ),
    0
  )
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

function activeProfileToday(): Date {
  return dateFromLocalDateKey(getLocalDateKey(new Date(), getActiveProfileTimezone()))
}

export function daysUntil(targetISO?: string | null, todayDate = activeProfileToday()): number {
  if (!targetISO) return Number.POSITIVE_INFINITY
  const today = startOfDay(todayDate)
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
