import type { ProposalItemView } from '../../proposals/types'
import { asRecord, formatCellValue, itemPrimarySummary } from '../shared/formatters'

const subscriptionDisplayName = (item: ProposalItemView): string => {
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const candidates = [subscriptionResultingRaw(item, 'name'), current.name, details.name]
  for (const candidate of candidates) {
    if (typeof candidate === 'string' && candidate.trim().length > 0) {
      return candidate.trim()
    }
  }
  return itemPrimarySummary(item)
}

export const subscriptionDetailCurrency = (item: ProposalItemView): string => {
  const value = subscriptionResultingRaw(item, 'currency')
  return typeof value === 'string' ? value.trim() : ''
}

const subscriptionCadenceSuffix = (frequency: unknown): string => {
  const raw = typeof frequency === 'string' ? frequency.trim().toLowerCase() : ''
  const map: Record<string, string> = {
    weekly: '/week',
    monthly: '/month',
    quarterly: '/quarter',
    yearly: '/year',
  }
  return map[raw] ?? (raw ? `/${raw}` : '')
}

/**
 * Resolve the canonical post-change value for a subscription field.
 *
 * Once an item has executed, `execution_result` is the authoritative persisted
 * subscription returned by the ledger. Pending items fall back to the proposed
 * revision snapshot. A replacement schedule describes the approved future rule;
 * the ledger response schedule describes the rule active at its as-of date.
 */
export const subscriptionResultingRaw = (item: ProposalItemView, key: string): unknown => {
  const executionResult = asRecord(item.execution_result)
  const details = asRecord(item.current_revision.details)
  const after = asRecord(details.after)
  const current = asRecord(details.current_subscription)
  const payload = asRecord(item.current_revision.payload)
  const sources =
    key === 'schedule'
      ? [after, executionResult, current, payload, details]
      : [executionResult, after, current, payload, details]
  for (const source of sources) {
    if (Object.prototype.hasOwnProperty.call(source, key) && source[key] !== undefined) {
      return source[key]
    }
  }
  return undefined
}

const subscriptionHeroAmount = (
  item: ProposalItemView
): { before: string | null; after: string | null; cadence: string } => {
  const details = asRecord(item.current_revision.details)
  const before = asRecord(details.before)
  const after = asRecord(details.after)
  const currency = subscriptionDetailCurrency(item)
  const schedule = asRecord(subscriptionResultingRaw(item, 'schedule'))
  const cadence = subscriptionCadenceSuffix(schedule.frequency)
  const fmt = (value: unknown, unit = currency): string | null =>
    typeof value === 'number' || typeof value === 'string'
      ? `${formatCellValue('amount', value)}${unit ? ` ${unit}` : ''}`
      : null
  const resulting = fmt(subscriptionResultingRaw(item, 'amount'))
  const amountChanged =
    item.action_type === 'update_subscription' &&
    (Object.prototype.hasOwnProperty.call(after, 'amount') ||
      Object.prototype.hasOwnProperty.call(after, 'currency'))
  const current = asRecord(details.current_subscription)
  const beforeCurrency =
    typeof before.currency === 'string'
      ? before.currency
      : typeof current.currency === 'string'
        ? current.currency
        : currency
  return {
    before: amountChanged ? fmt(before.amount ?? current.amount, beforeCurrency) : null,
    after: resulting,
    cadence,
  }
}

const subscriptionNextDueDate = (
  item: ProposalItemView
): { month: string; day: string; weekday: string } | null => {
  const raw = subscriptionResultingRaw(item, 'next_due_date')
  if (typeof raw !== 'string' || raw.trim().length === 0) {
    return null
  }
  const parsed = new Date(raw)
  if (Number.isNaN(parsed.getTime())) {
    return null
  }
  return {
    month: parsed.toLocaleDateString('en-US', { month: 'short' }).toUpperCase(),
    day: String(parsed.getUTCDate()),
    weekday: parsed.toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' }),
  }
}

export function buildSubscriptionDisplayModel(item: ProposalItemView) {
  return {
    name: subscriptionDisplayName(item),
    hero: subscriptionHeroAmount(item),
    billing: subscriptionNextDueDate(item),
  }
}
