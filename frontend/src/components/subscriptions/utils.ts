import type { SubscriptionResponse } from '@/shared/api/generated/model'

export const FREQUENCY_LABEL: Record<string, string> = {
  weekly: 'Weekly',
  monthly: 'Monthly',
  quarterly: 'Quarterly',
  yearly: 'Yearly',
}

export const FREQUENCY_SHORT: Record<string, string> = {
  weekly: 'WK',
  monthly: 'MO',
  quarterly: 'QT',
  yearly: 'YR',
}

export const FREQUENCY_ORDER = ['monthly', 'quarterly', 'yearly', 'weekly'] as const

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

export function normalizeMonthlyAmount(sub: SubscriptionResponse): number {
  switch (sub.frequency) {
    case 'weekly':
      return sub.amount * (52 / 12)
    case 'quarterly':
      return sub.amount / 3
    case 'yearly':
      return sub.amount / 12
    default:
      return sub.amount
  }
}

export function normalizeYearlyAmount(sub: SubscriptionResponse): number {
  switch (sub.frequency) {
    case 'weekly':
      return sub.amount * 52
    case 'quarterly':
      return sub.amount * 4
    case 'yearly':
      return sub.amount
    default:
      return sub.amount * 12
  }
}

export function startOfDay(date: Date): Date {
  const next = new Date(date)
  next.setHours(0, 0, 0, 0)
  return next
}

export function daysUntil(targetISO: string): number {
  const today = startOfDay(new Date())
  const target = startOfDay(new Date(`${targetISO}T00:00:00`))
  const diffMs = target.getTime() - today.getTime()
  return Math.round(diffMs / (1000 * 60 * 60 * 24))
}

export function formatDateLabel(iso: string): string {
  const parsed = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return iso
  return new Intl.DateTimeFormat('en-HK', {
    month: 'short',
    day: 'numeric',
  }).format(parsed)
}

export function getDueText(daysUntilBilling: number, dateLabel: string): string {
  if (daysUntilBilling < 0) return `Overdue · ${Math.abs(daysUntilBilling)}d`
  if (daysUntilBilling === 0) return 'Due today'
  if (daysUntilBilling === 1) return 'Due tomorrow'
  return `${dateLabel} · ${daysUntilBilling}d`
}

export type DueState = 'overdue' | 'today' | 'soon' | 'normal'

export function classifyDue(daysUntilBilling: number): DueState {
  if (daysUntilBilling < 0) return 'overdue'
  if (daysUntilBilling === 0) return 'today'
  if (daysUntilBilling <= 7) return 'soon'
  return 'normal'
}

/**
 * Stable monogram from a service name. Strips emojis and special chars,
 * keeps the first 2 letter-like chars (e.g. "Adobe Creative Cloud" -> "AC").
 */
export function getMonogram(name: string): string {
  const cleaned = name
    .replace(/[^A-Za-z0-9\u4e00-\u9fff\s]/g, '')
    .trim()
  if (!cleaned) return '#'

  const words = cleaned.split(/\s+/).filter(Boolean)
  if (words.length === 0) return '#'

  if (words.length === 1) {
    return words[0].slice(0, 2).toUpperCase()
  }
  return (words[0][0] + words[1][0]).toUpperCase()
}

/**
 * Deterministic muted brand color from a name.
 * Returns a desaturated tone that works against a near-white surface.
 */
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

export interface UpcomingBill {
  subscription: SubscriptionResponse
  dueDateISO: string
  daysFromToday: number
}

/**
 * Project the next billing date forward to land within the [today, today+windowDays] window.
 * Returns null if the projected date falls outside the window.
 */
function projectBillForward(
  sub: SubscriptionResponse,
  windowDays: number
): UpcomingBill | null {
  const baseDays = daysUntil(sub.next_billing_date)
  if (baseDays >= 0 && baseDays <= windowDays) {
    return { subscription: sub, dueDateISO: sub.next_billing_date, daysFromToday: baseDays }
  }

  if (baseDays >= 0) return null

  // Overdue: roll forward by frequency until it lands within the window
  const stepDays =
    sub.frequency === 'weekly'
      ? 7
      : sub.frequency === 'monthly'
        ? 30
        : sub.frequency === 'quarterly'
          ? 91
          : 365

  let candidate = baseDays
  let cursor = new Date(`${sub.next_billing_date}T00:00:00`)
  for (let i = 0; i < 12 && candidate < 0; i += 1) {
    cursor = new Date(cursor)
    cursor.setDate(cursor.getDate() + stepDays)
    candidate += stepDays
  }

  if (candidate < 0 || candidate > windowDays) return null

  const yyyy = cursor.getFullYear()
  const mm = String(cursor.getMonth() + 1).padStart(2, '0')
  const dd = String(cursor.getDate()).padStart(2, '0')
  return {
    subscription: sub,
    dueDateISO: `${yyyy}-${mm}-${dd}`,
    daysFromToday: candidate,
  }
}

export function collectUpcomingBills(
  subscriptions: SubscriptionResponse[],
  windowDays = 30
): UpcomingBill[] {
  const bills: UpcomingBill[] = []
  for (const sub of subscriptions) {
    if (!sub.active) continue
    const projected = projectBillForward(sub, windowDays)
    if (projected) bills.push(projected)
  }
  return bills.sort((a, b) => a.daysFromToday - b.daysFromToday)
}
