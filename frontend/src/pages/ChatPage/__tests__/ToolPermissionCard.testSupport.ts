import { vi } from 'vitest'

import type { FactRow } from '@/shared/api/streaming'
import type { ProposalGroupView } from '../proposals/types'

if (!HTMLElement.prototype.hasPointerCapture) {
  Object.defineProperty(HTMLElement.prototype, 'hasPointerCapture', {
    configurable: true,
    value: () => false,
  })
}

const transactionApiMocks = vi.hoisted(() => ({
  useAccountsForType: vi.fn(),
}))

const sharedApiMocks = vi.hoisted(() => ({
  useListCategoriesCategoriesGet: vi.fn(),
}))

const businessTagsMocks = vi.hoisted(() => ({
  useTransactionBusinessTags: vi.fn(),
}))

vi.mock('@/components/transactions/api', () => ({
  useAccountsForType: transactionApiMocks.useAccountsForType,
}))

vi.mock('@/shared/api', () => ({
  useListCategoriesCategoriesGet: sharedApiMocks.useListCategoriesCategoriesGet,
}))

vi.mock('@/components/transactions/useTransactionBusinessTags', () => ({
  useTransactionBusinessTags: businessTagsMocks.useTransactionBusinessTags,
  resolveBusinessTagOptions: (payload?: { tags?: Array<{ tag: string }> }) => {
    const apiTags = payload?.tags?.map((entry) => entry.tag).filter(Boolean) ?? []
    return Array.from(new Set(['固定支出', '日常开支', '意外支出', ...apiTags]))
  },
}))

const BUSINESS_TAGS_PAYLOAD = {
  tags: [
    { tag: '固定支出', count: 10 },
    { tag: '日常开支', count: 25 },
    { tag: '意外支出', count: 3 },
  ],
  total_transactions_with_business_tag: 38,
}

export const PROPOSAL_FACTS: FactRow[] = [
  {
    id: 'q_038',
    source: 'quant',
    kind: 'metric',
    label: 'Average income',
    display_value: '22,000 HKD',
    numeric_value: 22000,
    unit: 'HKD',
    currency: 'HKD',
    query_timestamp: '2026-05-01T00:00:00Z',
    fact_scope: 'user_financial',
  },
]

export function buildProposalGroup(tags?: string[]): ProposalGroupView {
  return {
    group_id: 'grp_1',
    kind: 'transaction_batch',
    status: 'pending',
    title: '1 transaction ready',
    summary: 'Review and approve',
    version: 3,
    created_at: '2026-04-13T00:00:00Z',
    approved_at: null,
    executed_at: null,
    expires_at: null,
    items: [
      {
        item_id: 'itm_1',
        display_order: 1,
        action_type: 'create_transaction',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: 'prop_1',
        current_revision: {
          revision_id: 'rev_1',
          supersedes_revision_id: null,
          summary: 'Spanish visa fee',
          details: {
            type_display: 'Expense',
            category_display: '旅行',
            accounts_display: 'From: 工商银行',
            date_display: '2026-04-13',
          },
          impact_snapshot: {},
          payload: {
            type: 'expense',
            amount: 450,
            currency: 'CNY',
            description: '西班牙签证代抢费用',
            date: '2026-04-13',
            source_account_id: 'acct_1',
            category_id: 'cat_1',
            ...(tags ? { tags } : {}),
          },
          status: 'pending',
          created_at: '2026-04-13T00:00:00Z',
        },
      },
    ],
  }
}

export function buildMixedProposalGroup(): ProposalGroupView {
  return {
    group_id: 'grp_mixed',
    kind: 'transaction_batch',
    status: 'pending',
    title: '2 transactions ready',
    summary: 'Review income and expense',
    version: 1,
    created_at: '2026-04-14T00:00:00Z',
    approved_at: null,
    executed_at: null,
    expires_at: null,
    items: [
      {
        item_id: 'itm_income',
        display_order: 1,
        action_type: 'create_transaction',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: 'prop_income',
        current_revision: {
          revision_id: 'rev_income',
          supersedes_revision_id: null,
          summary: 'Salary',
          details: {
            type_display: 'Income',
            category_display: '工资',
            accounts_display: 'From: 汇丰One',
            date_display: '2026-04-14',
          },
          impact_snapshot: {},
          payload: {
            type: 'income',
            amount: 2000,
            currency: 'HKD',
            description: '四月工资',
            date: '2026-04-14',
            source_account_id: 'acct_income',
            category_id: 'cat_income',
            tags: ['固定支出'],
          },
          status: 'pending',
          created_at: '2026-04-14T00:00:00Z',
        },
      },
      {
        item_id: 'itm_expense',
        display_order: 2,
        action_type: 'create_transaction',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: 'prop_expense',
        current_revision: {
          revision_id: 'rev_expense',
          supersedes_revision_id: null,
          summary: 'Lunch',
          details: {
            type_display: 'Expense',
            category_display: '餐饮',
            accounts_display: 'From: 汇丰One',
            date_display: '2026-04-14',
          },
          impact_snapshot: {},
          payload: {
            type: 'expense',
            amount: 450,
            currency: 'HKD',
            description: '午餐',
            date: '2026-04-14',
            source_account_id: 'acct_expense',
            category_id: 'cat_expense',
            tags: ['日常开支'],
          },
          status: 'pending',
          created_at: '2026-04-14T00:00:00Z',
        },
      },
    ],
  }
}

export function buildInterleavedMixedProposalGroup(): ProposalGroupView {
  const group = buildMixedProposalGroup()
  return {
    ...group,
    group_id: 'grp_interleaved_mixed',
    title: '3 transactions ready',
    items: [
      group.items[1],
      {
        ...group.items[0],
        display_order: 2,
      },
      {
        ...group.items[1],
        item_id: 'itm_expense_2',
        display_order: 3,
        legacy_proposal_id: 'prop_expense_2',
        current_revision: {
          ...group.items[1].current_revision,
          revision_id: 'rev_expense_2',
          summary: 'Coffee',
          details: {
            ...group.items[1].current_revision.details,
            type_display: 'Expense',
          },
          payload: {
            ...group.items[1].current_revision.payload,
            type: 'expense',
            amount: 25,
            description: 'Coffee',
          },
        },
      },
    ],
  }
}

export function buildInstallmentProposalGroup(): ProposalGroupView {
  return {
    group_id: 'grp_installment',
    kind: 'create_installment',
    status: 'pending',
    title: '1 installment ready',
    summary: 'Review and approve the installment below.',
    version: 1,
    created_at: '2026-04-14T00:00:00Z',
    approved_at: null,
    executed_at: null,
    expires_at: null,
    items: [
      {
        item_id: 'itm_installment',
        display_order: 1,
        action_type: 'create_installment',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: 'prop_installment',
        current_revision: {
          revision_id: 'rev_installment',
          supersedes_revision_id: null,
          summary: 'Sony Camera Installment',
          details: {
            account_display: '花呗',
            category_display: '购物 / 学习',
            tags_display: '固定支出',
            start_date: '2026-04-08',
          },
          impact_snapshot: {},
          payload: {
            name: '索尼相机分期',
            total_amount: 3068.06,
            currency: 'CNY',
            installments_total: 12,
            installment_amount: 255.67,
            start_date: '2026-04-08',
            next_due_date: '2026-05-08',
            account_id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            category_id: 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff',
            tags: ['固定支出'],
            fee_total: 248.15,
          },
          status: 'pending',
          created_at: '2026-04-14T00:00:00Z',
        },
      },
    ],
  }
}

export function buildSubscriptionChangeProposalGroup(): ProposalGroupView {
  return {
    group_id: 'grp_subscription',
    kind: 'subscription_change',
    status: 'pending',
    title: '5 subscription changes ready',
    summary: 'Review and approve subscription changes.',
    version: 7,
    created_at: '2026-05-01T00:00:00Z',
    approved_at: null,
    executed_at: null,
    expires_at: null,
    items: [
      {
        item_id: 'itm_create_subscription',
        display_order: 1,
        action_type: 'create_subscription',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: null,
        current_revision: {
          revision_id: 'rev_create_subscription',
          supersedes_revision_id: null,
          summary: 'Disney+',
          details: {
            name: 'Disney+',
            source_url: 'https://www.disneyplus.com',
            currency: 'HKD',
            frequency: 'monthly',
            billing_anchor_date: '2026-05-03',
            account_id: 'acct_1',
            category_id: 'cat_app',
          },
          impact_snapshot: {},
          payload: {
            name: 'Disney+',
            source_url: 'https://www.disneyplus.com',
            amount: 73,
            currency: 'HKD',
            frequency: 'monthly',
            billing_anchor_date: '2026-05-03',
            account_id: 'acct_1',
            category_id: 'cat_app',
            tags: ['固定支出'],
            auto_post: false,
            active: true,
          },
          status: 'pending',
          created_at: '2026-05-01T00:00:00Z',
        },
      },
      {
        item_id: 'itm_update_subscription',
        display_order: 2,
        action_type: 'update_subscription',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: null,
        current_revision: {
          revision_id: 'rev_update_subscription',
          supersedes_revision_id: null,
          summary: 'Update subscription sub_netflix',
          details: {
            subscription_id: 'sub_netflix',
            current_subscription: {
              id: 'sub_netflix',
              name: 'Netflix',
              amount: 18,
              currency: 'HKD',
              frequency: 'monthly',
              billing_anchor_date: '2026-04-15',
              active: true,
            },
            before: {
              amount: 18,
              billing_anchor_date: '2026-04-15',
            },
            after: {
              amount: 25,
              billing_anchor_date: '2026-05-15',
            },
          },
          impact_snapshot: {},
          payload: {
            subscription_id: 'sub_netflix',
            patch: {
              amount: 25,
              billing_anchor_date: '2026-05-15',
            },
          },
          status: 'pending',
          created_at: '2026-05-01T00:00:00Z',
        },
      },
      {
        item_id: 'itm_pause_subscription',
        display_order: 3,
        action_type: 'pause_subscription',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: null,
        current_revision: {
          revision_id: 'rev_pause_subscription',
          supersedes_revision_id: null,
          summary: 'Pause subscription sub_spotify',
          details: {
            subscription_id: 'sub_spotify',
            current_subscription: { id: 'sub_spotify', name: 'Spotify', active: true },
            before: { active: true },
            after: { active: false },
          },
          impact_snapshot: {},
          payload: { subscription_id: 'sub_spotify' },
          status: 'pending',
          created_at: '2026-05-01T00:00:00Z',
        },
      },
      {
        item_id: 'itm_resume_subscription',
        display_order: 4,
        action_type: 'resume_subscription',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: null,
        current_revision: {
          revision_id: 'rev_resume_subscription',
          supersedes_revision_id: null,
          summary: 'Resume subscription sub_icloud',
          details: {
            subscription_id: 'sub_icloud',
            current_subscription: { id: 'sub_icloud', name: 'iCloud', active: false },
            before: { active: false },
            after: { active: true },
          },
          impact_snapshot: {},
          payload: { subscription_id: 'sub_icloud' },
          status: 'pending',
          created_at: '2026-05-01T00:00:00Z',
        },
      },
      {
        item_id: 'itm_delete_subscription',
        display_order: 5,
        action_type: 'delete_subscription',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: null,
        current_revision: {
          revision_id: 'rev_delete_subscription',
          supersedes_revision_id: null,
          summary: 'Delete subscription sub_old',
          details: {
            subscription_id: 'sub_old',
            current_subscription: {
              id: 'sub_old',
              name: 'Old app',
              amount: 12,
              currency: 'HKD',
            },
            before: { name: 'Old app', amount: 12, currency: 'HKD' },
            after: { deleted: true },
            guardrail:
              'Approval deletes only the subscription plan. It does not delete historical transactions or journal entries.',
          },
          impact_snapshot: {},
          payload: { subscription_id: 'sub_old' },
          status: 'pending',
          created_at: '2026-05-01T00:00:00Z',
        },
      },
    ],
  }
}

export function buildSubscriptionRefChangeProposalGroup(): ProposalGroupView {
  return {
    group_id: 'grp_subscription_refs',
    kind: 'subscription_change',
    status: 'pending',
    title: '1 subscription change ready',
    summary: 'Review and approve the subscription change below.',
    version: 2,
    created_at: '2026-05-01T00:00:00Z',
    approved_at: null,
    executed_at: null,
    expires_at: null,
    items: [
      {
        item_id: 'itm_update_subscription_refs',
        display_order: 1,
        action_type: 'update_subscription',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: null,
        current_revision: {
          revision_id: 'rev_update_subscription_refs',
          supersedes_revision_id: null,
          summary: 'Update subscription sub_netflix',
          details: {
            subscription_id: 'sub_netflix',
            current_subscription: {
              id: 'sub_netflix',
              name: 'Netflix',
              account_id: 'aaaaaaaa-1111-1111-1111-111111111111',
              account_display: '汇丰One',
              category_id: 'cccccccc-1111-1111-1111-111111111111',
              category_display: '订阅 / App',
              active: true,
            },
            before: {
              account_id: 'aaaaaaaa-1111-1111-1111-111111111111',
              account_display: '汇丰One',
              category_id: 'cccccccc-1111-1111-1111-111111111111',
              category_display: '订阅 / App',
            },
            after: {
              account_id: 'aaaaaaaa-2222-2222-2222-222222222222',
              account_display: '信用卡',
              category_id: 'cccccccc-2222-2222-2222-222222222222',
              category_display: '旅行',
            },
          },
          impact_snapshot: {},
          payload: {
            subscription_id: 'sub_netflix',
            patch: {
              account_id: 'aaaaaaaa-2222-2222-2222-222222222222',
              category_id: 'cccccccc-2222-2222-2222-222222222222',
            },
          },
          status: 'pending',
          created_at: '2026-05-01T00:00:00Z',
        },
      },
    ],
  }
}

export function buildBudgetPlanProposalGroup(): ProposalGroupView {
  return {
    group_id: 'grp_budget',
    kind: 'budget_plan',
    status: 'pending',
    title: '2 budget plan options ready',
    summary: '',
    version: 4,
    created_at: '2026-05-01T00:00:00Z',
    approved_at: null,
    executed_at: null,
    expires_at: null,
    items: [
      {
        item_id: 'itm_raise',
        display_order: 1,
        action_type: 'save_budget_plan',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: null,
        current_revision: {
          revision_id: 'rev_raise',
          supersedes_revision_id: null,
          summary: 'Raise global budget',
          details: {
            month: '2026-05',
            currency: 'HKD',
            rationale: 'Based on average income [ref:q_038].',
            total_amount: 19000,
            category_allocated_amount: 16000,
            tag_allocated_amount: 15000,
            category_buffer: 3000,
            tag_buffer: 4000,
            previous_category_allocations: [
              { category_id: 'cat_app', amount: 1500 },
              { category_id: 'cat_transport', amount: 1200 },
              { category_id: 'cat_rent', amount: 5200 },
              { category_id: 'cat_travel', amount: 0 },
              { category_id: 'cat_gift', amount: 0 },
              { category_id: 'cat_social', amount: 0 },
              { category_id: 'cat_food', amount: 6000 },
              { category_id: 'cat_shopping', amount: 2000 },
            ],
            previous_tag_allocations: [
              { tag: '日常开支', amount: 7500 },
              { tag: '固定支出', amount: 7000 },
            ],
          },
          impact_snapshot: {},
          payload: {
            month: '2026-05',
            title: 'Raise global budget',
            rationale: 'Based on average income [ref:q_038].',
            total_amount: 19000,
            currency: 'HKD',
            allocations: [
              { category_id: 'cat_app', amount: 1500 },
              { category_id: 'cat_transport', amount: 1200 },
              { category_id: 'cat_rent', amount: 5200 },
              { category_id: 'cat_travel', amount: 0 },
              { category_id: 'cat_gift', amount: 0 },
              { category_id: 'cat_social', amount: 0 },
              { category_id: 'cat_food', amount: 7000 },
              { category_id: 'cat_shopping', amount: 1100 },
            ],
            tag_allocations: [
              { tag: '日常开支', amount: 8000 },
              { tag: '固定支出', amount: 7000 },
            ],
          },
          status: 'pending',
          created_at: '2026-05-01T00:00:00Z',
        },
      },
      {
        item_id: 'itm_reallocate',
        display_order: 2,
        action_type: 'save_budget_plan',
        status: 'pending',
        execution_result: null,
        legacy_proposal_id: null,
        current_revision: {
          revision_id: 'rev_reallocate',
          supersedes_revision_id: null,
          summary: 'Reallocate inside current cap',
          details: {
            month: '2026-05',
            currency: 'HKD',
            rationale: 'Shift category room without changing tag allocations.',
            total_amount: 18000,
            category_allocated_amount: 16000,
            tag_allocated_amount: 15000,
            category_buffer: 2000,
            tag_buffer: 3000,
            previous_category_allocations: [
              { category_id: 'cat_app', amount: 1500 },
              { category_id: 'cat_transport', amount: 1200 },
              { category_id: 'cat_rent', amount: 5200 },
              { category_id: 'cat_travel', amount: 0 },
              { category_id: 'cat_gift', amount: 0 },
              { category_id: 'cat_social', amount: 0 },
              { category_id: 'cat_food', amount: 6000 },
              { category_id: 'cat_shopping', amount: 2000 },
            ],
            previous_tag_allocations: [
              { tag: '日常开支', amount: 7500 },
              { tag: '固定支出', amount: 7000 },
            ],
          },
          impact_snapshot: {},
          payload: {
            month: '2026-05',
            title: 'Reallocate inside current cap',
            rationale: 'Shift category room without changing tag allocations.',
            total_amount: 18000,
            currency: 'HKD',
            allocations: [
              { category_id: 'cat_app', amount: 1500 },
              { category_id: 'cat_transport', amount: 1200 },
              { category_id: 'cat_rent', amount: 5200 },
              { category_id: 'cat_travel', amount: 0 },
              { category_id: 'cat_gift', amount: 0 },
              { category_id: 'cat_social', amount: 0 },
              { category_id: 'cat_food', amount: 6400 },
              { category_id: 'cat_shopping', amount: 1700 },
            ],
            tag_allocations: [
              { tag: '日常开支', amount: 8000 },
              { tag: '固定支出', amount: 7000 },
            ],
          },
          status: 'pending',
          created_at: '2026-05-01T00:00:00Z',
        },
      },
    ],
  }
}

export function setupToolPermissionCardMocks() {
  transactionApiMocks.useAccountsForType.mockReturnValue({
    data: {
      source_accounts: [
        { id: 'acct_1', name: '工商银行', currency_code: 'CNY' },
        {
          id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
          name: '花呗',
          currency_code: 'CNY',
        },
      ],
      destination_accounts: [],
    },
  })
  sharedApiMocks.useListCategoriesCategoriesGet.mockReturnValue({
    data: {
      items: [
        {
          id: 'cat_food',
          name: '餐饮',
          type: 'expense',
          full_path: '餐饮',
        },
        {
          id: 'cat_app',
          name: 'App 订阅',
          type: 'expense',
          full_path: 'App 订阅',
        },
        {
          id: 'cat_transport',
          name: '交通',
          type: 'expense',
          full_path: '交通',
        },
        {
          id: 'cat_rent',
          name: '住房',
          type: 'expense',
          full_path: '住房',
        },
        {
          id: 'cat_travel',
          name: '旅行',
          type: 'expense',
          full_path: '旅行',
        },
        {
          id: 'cat_gift',
          name: '礼物',
          type: 'expense',
          full_path: '礼物',
        },
        {
          id: 'cat_social',
          name: '社交',
          type: 'expense',
          full_path: '社交',
        },
        {
          id: 'cat_shopping',
          name: '购物',
          type: 'expense',
          full_path: '购物',
        },
        {
          id: 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff',
          name: '学习',
          type: 'expense',
          full_path: '购物 / 学习',
        },
      ],
    },
  })
  businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
    data: BUSINESS_TAGS_PAYLOAD,
    isLoading: false,
  })
}
