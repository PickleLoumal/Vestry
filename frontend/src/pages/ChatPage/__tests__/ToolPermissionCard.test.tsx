import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ProposalGroupView } from '../types'
import { ToolPermissionCard } from '../ToolPermissionCard'
import type { FactRow } from '@/shared/api/streaming'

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

const PROPOSAL_FACTS: FactRow[] = [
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

function buildProposalGroup(tags?: string[]): ProposalGroupView {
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

function buildMixedProposalGroup(): ProposalGroupView {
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

function buildInterleavedMixedProposalGroup(): ProposalGroupView {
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

function buildInstallmentProposalGroup(): ProposalGroupView {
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

function buildSubscriptionChangeProposalGroup(): ProposalGroupView {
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

function buildSubscriptionRefChangeProposalGroup(): ProposalGroupView {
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

function buildBudgetPlanProposalGroup(): ProposalGroupView {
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

describe('ToolPermissionCard proposal tag requirements', () => {
  beforeEach(() => {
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
  })

  it('disables approval when a pending transaction proposal is missing tags', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
    expect(screen.getByText('Select a tag for each proposal before approving.')).toBeInTheDocument()
    expect(screen.getByText('Not tagged')).toBeInTheDocument()
  })

  it('keeps approval enabled when all pending transaction proposals already have tags', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(
      screen.queryByText('Select a tag for each proposal before approving.')
    ).not.toBeInTheDocument()
    expect(screen.getByText('固定支出')).toBeInTheDocument()
    expect(screen.queryByText('Not tagged')).not.toBeInTheDocument()
  })

  it('stretches the memo footer content instead of centering it', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const memoFooter = screen.getByText('Review and approve').parentElement?.parentElement
    expect(memoFooter).not.toBeNull()
    expect(memoFooter).toHaveClass('items-stretch')
  })

  it('shows subtotal even when the proposal has only one transaction', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const subtotalLabel = screen.getByText('Subtotal:')
    expect(subtotalLabel).toBeInTheDocument()
    expect(subtotalLabel.parentElement).not.toBeNull()
    expect(subtotalLabel.parentElement).toHaveTextContent(/Subtotal:\s*450(?:\.0+)?\s*CNY/)
  })

  it('keeps an invoice footer spacer without decorative thank-you copy', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.queryByText('THANK YOU')).not.toBeInTheDocument()
    expect(screen.queryByText('For choosing Vestry')).not.toBeInTheDocument()
    expect(container.querySelector('[data-invoice-footer-spacer]')).not.toBeNull()
    const spacerCell = container.querySelector('[data-invoice-footer-spacer]')?.closest('td')
    expect(spacerCell).not.toBeNull()
    expect(spacerCell).toHaveAttribute('colspan', '5')
  })

  it('renders separate subtotals for income and expense sections in mixed batches', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildMixedProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByText('+2,000 HKD')).toBeInTheDocument()
    expect(screen.getByText('-450 HKD')).toBeInTheDocument()
    expect(screen.getAllByText('Subtotal:')).toHaveLength(2)
    expect(screen.queryByText('Income:')).not.toBeInTheDocument()
    expect(screen.queryByText('Expense:')).not.toBeInTheDocument()
    expect(screen.queryByText('Net:')).not.toBeInTheDocument()

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    expect(normalizedText.indexOf('+2,000 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Subtotal: 2,000 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('午餐')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('-450 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Subtotal: 450 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('+2,000 HKD')).toBeLessThan(
      normalizedText.indexOf('Subtotal: 2,000 HKD')
    )
    expect(normalizedText.indexOf('Subtotal: 2,000 HKD')).toBeLessThan(
      normalizedText.indexOf('午餐')
    )
    expect(normalizedText.indexOf('-450 HKD')).toBeLessThan(
      normalizedText.indexOf('Subtotal: 450 HKD')
    )
    expect(container.querySelectorAll('[data-section-subtotal-gap]')).toHaveLength(1)
  })

  it('keeps income and expense rows in separate contiguous invoice sections when backend order is interleaved', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildInterleavedMixedProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    expect(normalizedText.indexOf('午餐')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Coffee')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Subtotal: 475 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('四月工资')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Subtotal: 2,000 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('午餐')).toBeLessThan(normalizedText.indexOf('Coffee'))
    expect(normalizedText.indexOf('Coffee')).toBeLessThan(
      normalizedText.indexOf('Subtotal: 475 HKD')
    )
    expect(normalizedText.indexOf('Subtotal: 475 HKD')).toBeLessThan(
      normalizedText.indexOf('四月工资')
    )
    expect(normalizedText.indexOf('四月工资')).toBeLessThan(
      normalizedText.indexOf('Subtotal: 2,000 HKD')
    )
  })

  it('requires a budget plan scope before approving one scenario', () => {
    const onApproveProposalGroupItem = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildBudgetPlanProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onApproveProposalGroupItem={onApproveProposalGroupItem}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
        facts={PROPOSAL_FACTS}
      />
    )

    expect(screen.getByRole('tab', { name: 'Raise global budget' })).toHaveAttribute(
      'aria-selected',
      'true'
    )
    expect(screen.queryByText('Version 4')).not.toBeInTheDocument()
    expect(screen.getAllByText('Pending review')).toHaveLength(1)
    expect(screen.getByText('22,000 HKD')).toBeInTheDocument()
    expect(screen.queryByText(/\[ref:q_038\]/)).not.toBeInTheDocument()
    expect(screen.getByText('Reallocate inside current cap')).toBeInTheDocument()
    expect(screen.getAllByText('餐饮')).toHaveLength(1)
    expect(screen.getAllByText('购物')).toHaveLength(1)
    expect(screen.getAllByText('住房')).toHaveLength(1)
    expect(screen.getByText('+1,000 HKD')).toBeInTheDocument()
    expect(screen.getByText('-900 HKD')).toBeInTheDocument()
    expect(screen.queryByText('cat_food')).not.toBeInTheDocument()
    expect(screen.queryByText('cat_rent')).not.toBeInTheDocument()
    expect(screen.queryByText('cat_shopping')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Reallocate inside current cap' }))
    expect(screen.queryByText('22,000 HKD')).not.toBeInTheDocument()
    expect(screen.getByText('18,000 HKD')).toBeInTheDocument()
    expect(screen.getByText('+400 HKD')).toBeInTheDocument()
    expect(screen.getByText('-300 HKD')).toBeInTheDocument()
    expect(screen.queryByText('+1,000 HKD')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Raise global budget' }))
    const approveRaise = screen.getByRole('button', { name: 'Approve Raise global budget' })
    expect(approveRaise).toBeDisabled()

    fireEvent.change(screen.getByLabelText('Scope for Raise global budget'), {
      target: { value: 'this_month' },
    })
    expect(approveRaise).toBeEnabled()
    fireEvent.click(approveRaise)

    expect(onApproveProposalGroupItem).toHaveBeenCalledWith(
      42,
      'grp_budget',
      'itm_raise',
      4,
      { scope: 'this_month' },
      true
    )
  })

  it('renders installment proposals with display names and without source transaction fields', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByText('花呗')).toBeInTheDocument()
    expect(screen.getByText('购物 / 学习')).toBeInTheDocument()
    expect(screen.getByText('固定支出')).toBeInTheDocument()
    expect(screen.queryByText('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')).not.toBeInTheDocument()
    expect(screen.queryByText('bbbbbbbb-cccc-dddd-eeee-ffffffffffff')).not.toBeInTheDocument()
    expect(screen.queryByText('Source Transaction')).not.toBeInTheDocument()
    expect(screen.queryByText('Original Amount')).not.toBeInTheDocument()
    expect(screen.getByText('Auto Post')).toBeInTheDocument()
    expect(screen.getByText('Exclude from Budget')).toBeInTheDocument()
    expect(screen.getByText('Exclude from EI')).toBeInTheDocument()
  })

  it('falls back to ledger labels when installment revision details lose display names', () => {
    const group = buildInstallmentProposalGroup()
    const details = group.items[0].current_revision.details
    delete details.account_display
    delete details.category_display

    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByText('花呗')).toBeInTheDocument()
    expect(screen.getByText('购物 / 学习')).toBeInTheDocument()
    expect(screen.queryByText('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')).not.toBeInTheDocument()
    expect(screen.queryByText('bbbbbbbb-cccc-dddd-eeee-ffffffffffff')).not.toBeInTheDocument()
  })

  it('keeps footer actions visually stable while policy badge patch is pending', () => {
    const onEditProposalGroupItem = vi.fn(() => new Promise<void>(() => {}))
    const onApproveProposalGroup = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={onApproveProposalGroup}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={onEditProposalGroupItem}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Auto Post' }))

    const approve = screen.getByRole('button', { name: 'Approve' })
    expect(approve).not.toBeDisabled()
    expect(approve).toHaveAttribute('aria-disabled', 'true')

    fireEvent.click(approve)
    expect(onApproveProposalGroup).not.toHaveBeenCalled()
  })

  it('renders installment account, category, and tags as dropdown controls', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Edit installment' }))

    expect(screen.getAllByRole('combobox').length).toBeGreaterThanOrEqual(4)
    expect(screen.getByText('花呗 (CNY)')).toBeInTheDocument()
    expect(screen.getByText('购物 / 学习')).toBeInTheDocument()
    expect(screen.getByText('固定支出')).toBeInTheDocument()
    expect(
      screen.queryByDisplayValue('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')
    ).not.toBeInTheDocument()
    expect(screen.queryByDisplayValue('购物 / 学习')).not.toBeInTheDocument()
    expect(screen.queryByDisplayValue('固定支出')).not.toBeInTheDocument()
  })

  it('renders subscription names instead of the raw UUID summary', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByRole('heading', { name: 'Netflix' })).toBeInTheDocument()
    expect(screen.queryByText('Update subscription sub_netflix')).not.toBeInTheDocument()
  })

  it('offers edit controls only for create and update subscription changes', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getAllByRole('button', { name: 'Edit subscription' })).toHaveLength(2)
    expect(screen.getByRole('heading', { name: 'Disney+' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Spotify' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'iCloud' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Old app' })).toBeInTheDocument()
  })

  it('lets create subscription edits save selected tags without surfacing source URL', async () => {
    const user = userEvent.setup()
    const onEditProposalGroupItem = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={onEditProposalGroupItem}
      />
    )

    await user.click(screen.getAllByRole('button', { name: 'Edit subscription' })[0])
    expect(screen.queryByDisplayValue('https://www.disneyplus.com')).not.toBeInTheDocument()

    const tagSelect = screen
      .getAllByRole('combobox')
      .find((trigger) => trigger.textContent?.includes('固定支出'))
    expect(tagSelect).toBeDefined()
    await user.click(tagSelect as HTMLElement)
    await user.click(await screen.findByRole('option', { name: '日常开支' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(onEditProposalGroupItem).toHaveBeenCalledWith(
      42,
      'grp_subscription',
      'itm_create_subscription',
      7,
      {
        tags: ['日常开支'],
      }
    )
  })

  it('sends update subscription edits as a nested backend patch', () => {
    const onEditProposalGroupItem = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={onEditProposalGroupItem}
      />
    )

    fireEvent.click(screen.getAllByRole('button', { name: 'Edit subscription' })[1])
    fireEvent.change(screen.getByDisplayValue('25'), {
      target: { value: '30' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(onEditProposalGroupItem).toHaveBeenCalledWith(
      42,
      'grp_subscription',
      'itm_update_subscription',
      7,
      {
        patch: {
          amount: 30,
          billing_anchor_date: '2026-05-15',
        },
      }
    )
  })

  it('does not offer an Active editable field on update subscription edits', () => {
    // Even when an `active` change is present in the revision (legacy payloads),
    // the update card must not surface an Active editing control — pause/resume
    // own the active toggle (VES-171).
    const group = buildSubscriptionChangeProposalGroup()
    const updateItem = group.items[1]
    const updatePayload = updateItem.current_revision.payload as Record<string, unknown>
    const updateDetails = updateItem.current_revision.details as Record<string, unknown>
    updatePayload.patch = { ...(updatePayload.patch as object), active: false }
    updateDetails.after = { ...(updateDetails.after as object), active: false }
    // Isolate the update item so the pause/resume cards (which legitimately show an
    // "Active" status diff in read mode) cannot satisfy the assertion below.
    group.items = [updateItem]

    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Edit subscription' }))

    expect(screen.queryByText('Active')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Active' })).not.toBeInTheDocument()
  })

  it('preserves untouched update subscription patch fields when editing one field', () => {
    const onEditProposalGroupItem = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={onEditProposalGroupItem}
      />
    )

    fireEvent.click(screen.getAllByRole('button', { name: 'Edit subscription' })[1])
    fireEvent.change(screen.getByDisplayValue('25'), {
      target: { value: '30' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(onEditProposalGroupItem).toHaveBeenCalledWith(
      42,
      'grp_subscription',
      'itm_update_subscription',
      7,
      {
        patch: {
          amount: 30,
          billing_anchor_date: '2026-05-15',
        },
      }
    )
  })

  it('renders subscription account and category as names, not raw UUIDs', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionRefChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    // Account change still renders before → after; category surfaces as a (highlighted)
    // resulting badge only, so the old category label is intentionally not shown.
    expect(normalizedText).toContain('汇丰One')
    expect(normalizedText).toContain('信用卡')
    expect(normalizedText).toContain('旅行')
    expect(normalizedText).not.toContain('aaaaaaaa-1111-1111-1111-111111111111')
    expect(normalizedText).not.toContain('aaaaaaaa-2222-2222-2222-222222222222')
    expect(normalizedText).not.toContain('cccccccc-1111-1111-1111-111111111111')
    expect(normalizedText).not.toContain('cccccccc-2222-2222-2222-222222222222')
  })

  it('renders subscription update diffs and delete guardrails', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    expect(normalizedText).toContain('Netflix')
    expect(normalizedText).toContain('18 HKD')
    expect(normalizedText).toContain('25 HKD')
    expect(normalizedText).toContain('Old app')
    expect(normalizedText).toContain(
      'It does not delete historical transactions or journal entries.'
    )
  })
})
