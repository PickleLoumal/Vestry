import { ledgerBusinessTagCoveredByOptions } from '@/shared/businessTags'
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
  if (actionType !== 'create_installment') return false
  return !normalizedTagValues(payload.tags).some((tag) =>
    ledgerBusinessTagCoveredByOptions(tag, tagOptions)
  )
}

export const itemRequiresBudgetTag = (item: ProposalItemView, tagOptions: string[]): boolean =>
  item.status === 'pending' &&
  proposalMissingBudgetTag(item.action_type, item.current_revision.payload, tagOptions)
