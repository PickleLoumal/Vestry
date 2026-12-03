import { transactionRequiresBudgetTag } from '@/shared/businessTags'
import type { ProposalItemView } from '../../proposals/types'

export const normalizedTagValues = (value: unknown): string[] => {
  if (Array.isArray(value)) {
    return value.map((entry) => String(entry).trim()).filter(Boolean)
  }
  if (typeof value === 'string') {
    return value
      .split(',')
      .map((entry) => entry.trim())
      .filter(Boolean)
  }
  return []
}

export const proposalMissingBudgetTag = (
  actionType: ProposalItemView['action_type'],
  payload: Record<string, unknown>,
  tagOptions: string[]
): boolean => {
  const source = Array.isArray(payload.sources) ? payload.sources[0] : undefined
  const expense = actionType === 'create_transaction'
    && transactionRequiresBudgetTag(String(payload.type ?? payload.transaction_type))
    && source?.record_kind !== 'balance_adjustment'
  return (expense || actionType === 'create_installment')
    && !normalizedTagValues(payload.tags).some((tag) => tagOptions.includes(tag))
}

export const itemRequiresBudgetTag = (item: ProposalItemView, tagOptions: string[]): boolean =>
  item.status === 'pending' &&
  proposalMissingBudgetTag(item.action_type, item.current_revision.payload, tagOptions)
