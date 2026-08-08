import { describe, expect, it } from 'vitest'

import { EDITABLE_FIELDS_BY_ACTION } from '@/components/tool-permission/ToolPermissionCard/shared/fieldConfig'
import {
  budgetPlanAllocationRows,
  budgetPlanScenarioDisplayTitle,
  buildBudgetPlanScenarioMeta,
  formatBudgetPlanMonthLabel,
} from '../ToolPermissionCard/budgetPlan'
import { buildBudgetAllocationSankeyData } from '../ToolPermissionCard/budgetPlan/BudgetAllocationSankey'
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
        schedule: {
          revision_id: 'revision_1',
          frequency: 'monthly',
          effective_from: '2026-04-01',
          effective_until: null,
          timezone: 'Asia/Hong_Kong',
          day_mode: 'day_of_month',
          day_of_month: 15,
        },
        next_due_date: '2026-05-15',
      },
      before: { amount: 18 },
      after: { amount: 25 },
    },
    impact_snapshot: {},
    payload: {
      subscription_id: 'sub_netflix',
      patch: { amount: 25 },
    },
    status: 'pending',
    created_at: '2026-05-01T00:00:00Z',
  },
})

describe('ToolPermissionCard.helpers', () => {
  it('builds nested subscription edit patches without dropping untouched patch fields', () => {
    const item = subscriptionUpdateItem()
    const patchField: ProposalFieldConfig = {
      key: 'patch',
      label: 'Metadata changes',
      kind: 'json',
    }

    expect(initialDraftValueForField(item, patchField)).toContain('"amount": 25')
    expect(buildEditPatch(item, { patch: '{"amount":30}' }, { patch: '{"amount":25}' })).toEqual({
      patch: { amount: 30 },
    })
  })

  it('parses one complete Goal definition revision from the JSON edit field', () => {
    const item: ProposalItemView = {
      item_id: 'itm_goal',
      display_order: 1,
      action_type: 'create_goal',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'rev_goal',
        supersedes_revision_id: null,
        summary: 'Keep liquidity resilient',
        details: {},
        impact_snapshot: {},
        payload: {
          definition: {
            title: 'Keep liquidity resilient',
            importance: 'essential',
            effective_from: '2026-08-07',
            factors: [],
          },
        },
        status: 'pending',
        created_at: '2026-06-06T00:00:00Z',
      },
    }
    const field: ProposalFieldConfig = {
      key: 'definition',
      label: 'Definition',
      kind: 'json',
    }

    expect(initialDraftValueForField(item, field)).toContain('"importance": "essential"')
    expect(
      buildEditPatch(
        item,
        {
          definition:
            '{"title":"Keep liquidity resilient","importance":"essential","effective_from":"2026-08-07","factors":[]}',
        },
        {
          definition:
            '{"title":"Keep liquidity resilient","importance":"standard","effective_from":"2026-08-07","factors":[]}',
        }
      )
    ).toEqual({
      definition: {
        title: 'Keep liquidity resilient',
        importance: 'essential',
        effective_from: '2026-08-07',
        factors: [],
      },
    })
  })

  it('uses definition, lifecycle, and funds edit contracts without a generic Goal patch', () => {
    const fieldsFor = (action: string) => EDITABLE_FIELDS_BY_ACTION[action] ?? []

    expect(fieldsFor('create_goal').map((field) => field.key)).toEqual(['definition'])
    expect(fieldsFor('revise_goal_definition').map((field) => field.key)).toEqual(['definition'])
    expect(fieldsFor('transition_goal_lifecycle').map((field) => field.key)).toEqual([
      'to_state',
      'reason',
    ])
    expect(fieldsFor('update_goal')).toEqual([])
    expect(fieldsFor('contribute_goal_funds').map((field) => field.key)).toContain(
      'source_account_id'
    )
    expect(fieldsFor('release_goal_funds').map((field) => field.key)).toContain(
      'destination_account_id'
    )
    expect(fieldsFor('contribute_goal_funds').map((field) => field.key)).not.toContain('goal_id')
    expect(fieldsFor('release_goal_funds').map((field) => field.key)).not.toContain('goal_id')
    expect(fieldsFor('contribute_goal_funds').map((field) => field.key)).not.toContain(
      'fx_fee_currency'
    )
    expect(fieldsFor('release_goal_funds').map((field) => field.key)).not.toContain(
      'fx_fee_currency'
    )
    expect(fieldsFor('bind_goal_funding').map((field) => field.key)).toEqual([
      'funding_mode',
      'existing_account_id',
    ])
    expect(fieldsFor('archive_goal').map((field) => field.key)).toEqual([
      'replacement_account_ids',
      'fx_overrides',
    ])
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
      {
        key: 'cat_food',
        label: '餐饮',
        amount: 7000,
        previousAmount: 6000,
        delta: 1000,
        threeMonthAverage: null,
        allocationStats: null,
      },
    ])
    expect(formatBudgetPlanDelta(1000, 'HKD')).toBe('+1,000 HKD')
    expect(formatBudgetPlanDelta(null, 'HKD')).toBe('—')
  })

  it('formats budget plan months as readable labels', () => {
    expect(formatBudgetPlanMonthLabel('2026-05')).toBe('2026 May')
    expect(formatBudgetPlanMonthLabel('bad-month')).toBe('bad-month')
  })

  it('strips a trailing hero amount from budget plan scenario titles', () => {
    expect(budgetPlanScenarioDisplayTitle('平衡方案 — 25,000 HKD', 25000, 'HKD')).toBe('平衡方案')
    expect(budgetPlanScenarioDisplayTitle('Raise global budget - 40,000 HKD', 40000, 'HKD')).toBe(
      'Raise global budget'
    )
    expect(budgetPlanScenarioDisplayTitle('平衡方案 — 25,000 HKD', 20000, 'HKD')).toBe(
      '平衡方案 — 25,000 HKD'
    )
    expect(budgetPlanScenarioDisplayTitle('平衡方案 — 25,000 USD', 25000, 'HKD')).toBe(
      '平衡方案 — 25,000 USD'
    )
    expect(budgetPlanScenarioDisplayTitle('Raise global budget', 40000, 'HKD')).toBe(
      'Raise global budget'
    )
  })

  it('reads previous budget total amounts for change display', () => {
    const item: ProposalItemView = {
      item_id: 'itm_budget',
      display_order: 1,
      action_type: 'save_budget_plan',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'rev_budget',
        supersedes_revision_id: null,
        summary: 'Budget plan',
        details: {
          previous_total_amount: 18000,
          total_amount: 19000,
          currency: 'HKD',
        },
        impact_snapshot: {},
        payload: {
          total_amount: 19000,
          currency: 'HKD',
        },
        status: 'pending',
        created_at: '2026-05-01T00:00:00Z',
      },
    }

    expect(buildBudgetPlanScenarioMeta(item).previousTotalAmount).toBe(18000)
  })

  it('appends budget buffer as the last sankey target', () => {
    const rows = budgetPlanAllocationRows(
      [
        { category_id: 'cat_food', amount: 7000 },
        { category_id: 'cat_rent', amount: 5200 },
      ],
      'category_id',
      new Map([
        ['cat_food', '餐饮'],
        ['cat_rent', '住房'],
      ])
    )

    const { data } = buildBudgetAllocationSankeyData(rows, 3000)

    expect(data.nodes.at(-1)).toEqual({ name: 'Buffer' })
    expect(data.links.at(-1)).toEqual({ source: 0, target: 3, value: 3000 })
  })

  it('builds subscription display models', () => {
    const model = buildSubscriptionDisplayModel(subscriptionUpdateItem())
    expect(model.name).toBe('Netflix')
    expect(model.hero.after).toBe('25 HKD')
    expect(model.billing?.day).toBe('15')
  })
})
