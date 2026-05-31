import { describe, expect, it } from 'vitest'

import { budgetPlanAllocationRows } from '../ToolPermissionCard/budgetPlan'
import { formatBudgetPlanDelta } from '../ToolPermissionCard/budgetPlan/helpers'
import { finalInstallmentDueDate } from '../ToolPermissionCard/installment/helpers'
import { buildEditPatch, initialDraftValueForField } from '../ToolPermissionCard/shared/drafts'
import type { ProposalFieldConfig } from '../ToolPermissionCard/shared/types'
import { buildSubscriptionDisplayModel } from '../ToolPermissionCard/subscription/displayModel'
import type { ProposalItemView } from '../proposals/types'

const localDateKey = (date: Date | null | undefined): string | null =>
  date
    ? `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(
        date.getDate()
      ).padStart(2, '0')}`
    : null

const subscriptionUpdateItem = (): ProposalItemView => ({
  item_id: 'itm_update_subscription',
  display_order: 1,
  action_type: 'update_subscription',
  status: 'pending',
  execution_result: null,
  legacy_proposal_id: null,
  current_revision: {
    revision_id: 'rev_update_subscription',
    supersedes_revision_id: null,
    summary: 'Update subscription sub_netflix',
    details: {
      current_subscription: {
        id: 'sub_netflix',
        name: 'Netflix',
        amount: 18,
        currency: 'HKD',
        frequency: 'monthly',
        billing_anchor_date: '2026-04-15',
      },
      before: { amount: 18, billing_anchor_date: '2026-04-15' },
      after: { amount: 25, billing_anchor_date: '2026-05-15' },
    },
    impact_snapshot: {},
    payload: {
      subscription_id: 'sub_netflix',
      patch: { amount: 25, billing_anchor_date: '2026-05-15' },
    },
    status: 'pending',
    created_at: '2026-05-01T00:00:00Z',
  },
})

describe('ToolPermissionCard.helpers', () => {
  it('builds nested subscription edit patches without dropping untouched patch fields', () => {
    const item = subscriptionUpdateItem()
    const amountField: ProposalFieldConfig = { key: 'amount', label: 'Amount', kind: 'number' }

    expect(initialDraftValueForField(item, amountField)).toBe('25')
    expect(
      buildEditPatch(
        item,
        { amount: '30', billing_anchor_date: '2026-05-15' },
        { amount: '25', billing_anchor_date: '2026-05-15' }
      )
    ).toEqual({ patch: { amount: 30, billing_anchor_date: '2026-05-15' } })
  })

  it('calculates installment due dates with month-end clamping', () => {
    expect(localDateKey(finalInstallmentDueDate('2026-01-31', 'monthly', 2))).toBe('2026-02-28')
  })

  it('formats budget allocations and deltas', () => {
    const rows = budgetPlanAllocationRows(
      [{ category_id: 'cat_food', amount: 7000 }],
      'category_id',
      new Map([['cat_food', '餐饮']]),
      new Map([['cat_food', 6000]])
    )
    expect(rows).toEqual([
      { key: 'cat_food', label: '餐饮', amount: 7000, previousAmount: 6000, delta: 1000 },
    ])
    expect(formatBudgetPlanDelta(1000, 'HKD')).toBe('+1,000 HKD')
    expect(formatBudgetPlanDelta(null, 'HKD')).toBe('—')
  })

  it('builds subscription display models', () => {
    const model = buildSubscriptionDisplayModel(subscriptionUpdateItem())
    expect(model.name).toBe('Netflix')
    expect(model.hero.after).toBe('25 HKD')
    expect(model.billing?.day).toBe('15')
  })
})
