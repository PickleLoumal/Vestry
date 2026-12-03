import { expect, it } from 'vitest'
import { BUDGET_TAGS } from '@/shared/businessTags'
import { proposalMissingBudgetTag } from './businessTags'

it('requires a budget tag for spending, including spending excluded from a budget', () => {
  for (const fields of [{}, { exclude_from_budget: true }, { entry_kind: 'adjustment' }]) {
    expect(proposalMissingBudgetTag('create_transaction', { type: 'expense', ...fields, tags: ['Trip'] }, BUDGET_TAGS)).toBe(true)
  }
  for (const type of ['income', 'transfer']) {
    expect(proposalMissingBudgetTag('create_transaction', { type, tags: [] }, BUDGET_TAGS)).toBe(false)
  }
  expect(proposalMissingBudgetTag('create_transaction', { type: 'expense', sources: [{record_kind: 'balance_adjustment'}] }, BUDGET_TAGS)).toBe(false)
  expect(proposalMissingBudgetTag('create_transaction', { type: 'expense', tags: ['Daily Expenses'] }, BUDGET_TAGS)).toBe(false)
  expect(proposalMissingBudgetTag('create_installment', { tags: [] }, BUDGET_TAGS)).toBe(true)
})
