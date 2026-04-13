import { render, screen } from '@testing-library/react'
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

describe('ToolPermissionCard proposal tag requirements', () => {
  beforeEach(() => {
    transactionApiMocks.useAccountsForType.mockReturnValue({
      data: {
        source_accounts: [{ id: 'acct_1', name: '工商银行', currency_code: 'CNY' }],
        destination_accounts: [],
      },
    })
    sharedApiMocks.useListCategoriesCategoriesGet.mockReturnValue({
      data: { items: [] },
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
    expect(screen.getByText('Select a tag for each transaction before approving.')).toBeInTheDocument()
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
      screen.queryByText('Select a tag for each transaction before approving.')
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
})
