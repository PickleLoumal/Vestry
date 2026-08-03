import type { ProposalItemView } from '../../proposals/types'
import { asRecord, formatCellValue, itemPrimarySummary } from '../shared/formatters'

const subscriptionDisplayName = (item: ProposalItemView): string => {
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const candidates = [current.name, item.current_revision.payload.name, details.name]
  for (const candidate of candidates) {
    if (typeof candidate === 'string' && candidate.trim().length > 0) {
      return candidate.trim()
    }
  }
  return itemPrimarySummary(item)
}

const subscriptionDetailCurrency = (item: ProposalItemView): string => {
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const after = asRecord(details.after)
  const before = asRecord(details.before)
  for (const source of [current, after, before]) {
    if (typeof source.currency === 'string' && source.currency.trim().length > 0) {
      return source.currency.trim()
    }
  }
  const payloadCurrency = item.current_revision.payload.currency
  return typeof payloadCurrency === 'string' && payloadCurrency.trim().length > 0
    ? payloadCurrency.trim()
    : ''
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
 * revision snapshot.
 */
export const subscriptionResultingRaw = (item: ProposalItemView, key: string): unknown => {
  const executionResult = asRecord(item.execution_result)
  const details = asRecord(item.current_revision.details)
  const after = asRecord(details.after)
  const current = asRecord(details.current_subscription)
  const payload = asRecord(item.current_revision.payload)
  for (const source of [executionResult, after, current, payload, details]) {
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
  const detailsSchedule = asRecord(details.after_schedule)
  const cadence = subscriptionCadenceSuffix(detailsSchedule.frequency ?? schedule.frequency)
  const fmt = (value: unknown): string | null =>
    typeof value === 'number'
      ? `${formatCellValue('amount', value)}${currency ? ` ${currency}` : ''}`
      : null
  const resulting = fmt(subscriptionResultingRaw(item, 'amount'))
  const amountChanged =
    item.action_type === 'update_subscription' &&
    Object.prototype.hasOwnProperty.call(after, 'amount')
  return {
    before: amountChanged ? fmt(before.amount) : null,
    after: resulting,
    cadence,
  }
}

const subscriptionNextDueDate = (
  item: ProposalItemView
): { month: string; day: string; weekday: string } | null => {
  const details = asRecord(item.current_revision.details)
  const raw = subscriptionResultingRaw(item, 'next_due_date') ?? details.after_next_due_date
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
