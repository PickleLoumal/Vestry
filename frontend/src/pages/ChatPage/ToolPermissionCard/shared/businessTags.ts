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

export const itemRequiresBudgetTag = (item: ProposalItemView, tagOptions: string[]): boolean => {
  if (
    (item.action_type !== 'create_transaction' && item.action_type !== 'create_installment') ||
    item.status !== 'pending'
  ) {
    return false
  }
  const type = String(item.current_revision.payload.type ?? '')
    .trim()
    .toLowerCase()
  if (item.action_type === 'create_transaction' && type === 'transfer') {
    return false
  }
  return !normalizedTagValues(item.current_revision.payload.tags).some((tag) =>
    ledgerBusinessTagCoveredByOptions(tag, tagOptions)
  )
}
