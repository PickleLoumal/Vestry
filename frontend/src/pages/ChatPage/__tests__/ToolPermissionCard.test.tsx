import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ProposalGroupView } from '../types'
import { ToolPermissionCard } from '../ToolPermissionCard'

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
    expect(normalizedText.indexOf('Subtotal: 2,000 HKD')).toBeLessThan(normalizedText.indexOf('午餐'))
    expect(normalizedText.indexOf('-450 HKD')).toBeLessThan(normalizedText.indexOf('Subtotal: 450 HKD'))
    expect(container.querySelectorAll('[data-section-subtotal-gap]')).toHaveLength(1)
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
    expect(
      screen.queryByText('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')
    ).not.toBeInTheDocument()
    expect(
      screen.queryByText('bbbbbbbb-cccc-dddd-eeee-ffffffffffff')
    ).not.toBeInTheDocument()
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
    expect(screen.queryByDisplayValue('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')).not.toBeInTheDocument()
    expect(screen.queryByDisplayValue('购物 / 学习')).not.toBeInTheDocument()
    expect(screen.queryByDisplayValue('固定支出')).not.toBeInTheDocument()
  })
})
