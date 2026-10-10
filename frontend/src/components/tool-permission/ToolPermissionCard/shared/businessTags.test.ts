import { expect, it } from 'vitest'
import { proposalMissingBudgetTag } from './businessTags'

it('keeps optional transaction tags out of the approval gate', () => {
  expect(
    proposalMissingBudgetTag(
      'create_transaction',
      { type: 'expense', exclude_from_budget: true, tags: [] },
      []
    )
  ).toBe(false)
  expect(
    proposalMissingBudgetTag(
      'create_transaction',
      { type: 'expense', entry_kind: 'adjustment', tags: [] },
      []
    )
  ).toBe(false)
  expect(proposalMissingBudgetTag('create_transaction', { type: 'expense', tags: [] }, [])).toBe(
    false
  )
  expect(proposalMissingBudgetTag('create_transaction', { type: 'income', tags: [] }, [])).toBe(
    false
  )
  expect(proposalMissingBudgetTag('create_installment', { tags: [] }, [])).toBe(true)
})
