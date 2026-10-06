import { daysUntil } from '@/components/subscriptions/utils'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import type { ProposalItemView } from '../../proposals/types'

export const humanizeKey = (key: string): string =>
  key
    .split('_')
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(' ')

export const asRecord = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}

export const formatCellValue = (key: string, value: unknown): string => {
  if (value === null || value === undefined || value === '') {
    return '—'
  }
  if (typeof value === 'boolean') {
    return value ? 'Yes' : 'No'
  }
  if (Array.isArray(value)) {
    const parts = value.map((item) => String(item).trim()).filter(Boolean)
    return parts.length > 0 ? parts.join(', ') : '—'
  }
  if (typeof value === 'number') {
    if (key === 'amount' || key.endsWith('_amount') || key.endsWith('_total')) {
      return value.toLocaleString(undefined, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 2,
      })
    }
    return String(value)
  }
  return String(value)
}

export const itemPrimarySummary = (item: ProposalItemView): string => {
  const payload = item.current_revision.payload
  const named = payload.description ?? payload.name ?? item.current_revision.summary
  return typeof named === 'string' && named.trim().length > 0
    ? named.trim()
    : item.current_revision.summary || humanizeKey(item.action_type)
}

export const itemAmountSummary = (item: ProposalItemView): string | null => {
  const payload = item.current_revision.payload
  const amountKeys = ['amount', 'total_amount', 'installment_amount'] as const
  for (const key of amountKeys) {
    const value = payload[key]
    if (typeof value === 'number') {
      const currency = typeof payload.currency === 'string' ? payload.currency.trim() : ''
      return `${formatCellValue(key, value)}${currency ? ` ${currency}` : ''}`
    }
  }
  return null
}

/** Human relative label for a due date (e.g. "Today", "In 5 days", "2 weeks ago"). */
export const formatRelativeDueDate = (
  iso: string,
  timezone: string = getActiveProfileTimezone()
): string => {
  const today = dateFromLocalDateKey(getLocalDateKey(new Date(), timezone))
  const days = daysUntil(iso.slice(0, 10), today)
  if (days === 0) return 'Today'
  if (days === 1) return 'Tomorrow'
  if (days === -1) return 'Yesterday'
  const abs = Math.abs(days)
  const span =
    abs < 14
      ? `${abs} days`
      : abs < 60
        ? `${Math.round(abs / 7)} weeks`
        : abs < 365
          ? `${Math.round(abs / 30)} months`
          : `${Math.round(abs / 365)} years`
  return days > 0 ? `In ${span}` : `${span} ago`
}
