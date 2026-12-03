import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import './ToolPermissionCard.testSupport'
import { toast } from 'sonner'
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }))
import { useListCategoriesCategoriesGet } from '@/shared/api'
import { TOOL_PERMISSION_CATEGORIES } from '../ToolPermissionCard/fixtures'
import { ToolPermissionCard } from './ProposalCardHarness'
import { buildProposalGroup, setupToolPermissionCardMocks } from './ToolPermissionCard.testSupport'

vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))

vi.mock('@/components/accounts/accountPreviewApi', () => ({
  useAccountPreview: () => ({ data: undefined }),
}))
vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))

beforeEach(() => {
  setupToolPermissionCardMocks()
  vi.mocked(useListCategoriesCategoriesGet).mockReturnValue({
    data: {
      items: TOOL_PERMISSION_CATEGORIES.map((category) => ({
        depth: 0,
        is_leaf: true,
        ...category,
      })),
    },
  } as ReturnType<typeof useListCategoriesCategoriesGet>)
})

function changeGroup(status: 'pending' | 'approved' | 'rejected' = 'pending') {
  const group = buildProposalGroup()
  group.kind = 'transaction_change'
  group.title = 'Transaction change'
  group.summary = ''
  group.status = status
  const item = group.items[0]
  group.items = [item]
  item.action_type = 'revise_transaction'
  item.status = status
  item.current_revision.payload = {
    transaction_id: 'tx',
    expected_journal_entry_id: 'journal',
    patch: { amount: '120' },
  }
  item.current_revision.details = {
    before: {
      type: 'expense',
      source_account_id: 'acct_1',
      category_id: 'cat_food',
      tags: ['Daily Expenses', 'vacation'],
      amount: '100',
      currency: 'HKD',
      description: 'Lunch',
      date: '2026-09-22',
    },
    after: {
      type: 'expense',
      source_account_id: 'acct_1',
      category_id: 'cat_food',
      tags: ['Daily Expenses', 'vacation'],
      amount: '120',
      currency: 'HKD',
      description: 'Lunch',
      date: '2026-09-22',
    },
    before_display: { source_account_display: 'Cash' },
    after_display: {},
    changed_fields: ['amount'],
  }
  return group
}

it('shows the actual difference and uses the existing source workbook for editing', () => {
  render(
    <ToolPermissionCard
      proposalGroup={changeGroup()}
      messageId={42}
      canAct
      onApproveProposalGroup={vi.fn()}
      onRejectProposalGroup={vi.fn()}
      onEditProposalGroupItem={vi.fn()}
    />
  )
  expect(screen.getByText('Vestry would like to update this transaction.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
  expect(screen.getByLabelText('120 HKD')).toBeInTheDocument()
  expect(screen.getByLabelText('100 HKD')).toBeInTheDocument()
  expect(screen.queryByText('Memo')).not.toBeInTheDocument()
  expect(screen.queryByText('Transaction change.csv')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Edit transaction/ })).not.toBeInTheDocument()
})

it.each(['approved', 'rejected'] as const)('keeps %s status inside the card', (status) => {
  const { container } = render(
    <ToolPermissionCard proposalGroup={changeGroup(status)} messageId={42} canAct />
  )
  const card = container.querySelector('.text-card-foreground')
  expect(card).not.toBeNull()
  expect(within(card as HTMLElement).getByRole('status')).toHaveTextContent(
    status === 'approved' ? 'Approved' : 'Rejected'
  )
  expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
})

it('keeps only transaction context and actual changes, with the old description struck through', () => {
  const group = changeGroup('approved')
  group.items[0].current_revision.details = {
    before: {
      amount: '158.0000',
      currency: 'HKD',
      description: '晚餐 Five Guys',
      category_id: 'cat_food',
      source_account_id: 'acct_1',
      date: '2026-09-01',
    },
    after: {
      amount: '158.0000',
      currency: 'HKD',
      description: '和朋友一起',
      date: '2026-09-01',
      category_id: 'cat_social',
      source_account_id: 'acct_1',
    },
    before_display: { source_account_display: 'HSBC Mastercard', category_display: '餐饮' },
    after_display: { category_display: '社交' },
    changed_fields: ['category_id', 'description'],
  }
  render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct />)
  const card = within(screen.getByRole('region', { name: 'Transaction change' }))
  expect(card.getAllByText('晚餐 Five Guys')).toHaveLength(1)
  expect(card.getByText('晚餐 Five Guys').tagName).toBe('DEL')
  expect(card.getByText('餐饮').tagName).toBe('DEL')
  expect(card.getByText('餐饮').closest('button')).toBe(
    card.getByRole('button', { name: 'Category: 社交' })
  )
  expect(card.getByText('和朋友一起')).toBeInTheDocument()
  expect(card.getByText('社交')).toBeInTheDocument()
  expect(card.getByLabelText('158 HKD')).toBeInTheDocument()
  expect(card.queryByText('Description')).not.toBeInTheDocument()
  expect(card.queryByText('Transaction change')).not.toBeInTheDocument()
  expect(card.queryByText('→')).not.toBeInTheDocument()
})

it('combines changed amount and currency and does not repeat the old amount in context', () => {
  const group = changeGroup()
  const details = group.items[0].current_revision.details
  details.after = { amount: '120.5000', currency: 'USD', description: 'Lunch' }
  details.changed_fields = ['amount', 'currency']
  render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct />)
  const card = within(screen.getByRole('region', { name: 'Transaction change' }))
  expect(card.getAllByLabelText('100 HKD')).toHaveLength(1)
  expect(card.getByLabelText('120.5 USD')).toBeInTheDocument()
  expect(card.getByRole('combobox', { name: 'Currency' })).toHaveTextContent('USD')
})

it('opens the native category pill directly and saves the selected ID without approving', async () => {
  const group = changeGroup()
  const edit = vi.fn().mockResolvedValue(undefined)
  const approve = vi.fn()
  render(
    <ToolPermissionCard
      proposalGroup={group}
      messageId={42}
      canAct
      onEditProposalGroupItem={edit}
      onApproveProposalGroup={approve}
    />
  )
  fireEvent.click(screen.getByRole('button', { name: 'Category: 餐饮' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Search categories' }), {
    target: { value: '社交' },
  })
  fireEvent.click(await screen.findByRole('button', { name: '社交' }))
  await waitFor(() =>
    expect(edit).toHaveBeenCalledWith(42, group.group_id, group.items[0].item_id, group.version, {
      patch: { category_id: 'cat_social' },
    })
  )
  expect(approve).not.toHaveBeenCalled()
  expect(
    screen.queryByRole('button', { name: /Edit transaction|Save changes/ })
  ).not.toBeInTheDocument()
})

it('uses the native ledger tag menu and retains unrelated tags', async () => {
  const group = changeGroup()
  const edit = vi.fn().mockResolvedValue(undefined)
  render(
    <ToolPermissionCard
      proposalGroup={group}
      messageId={42}
      canAct
      onEditProposalGroupItem={edit}
    />
  )
  fireEvent.click(screen.getByRole('button', { name: /Ledger tag:/ }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Search ledger tags' }), {
    target: { value: 'Fixed Expenses' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Fixed' }))
  await waitFor(() =>
    expect(edit).toHaveBeenCalledWith(42, group.group_id, group.items[0].item_id, group.version, {
      patch: { tags: ['vacation', 'Fixed Expenses'] },
    })
  )
})

it('disables direct editing on an approved snapshot', () => {
  const edit = vi.fn()
  render(
    <ToolPermissionCard
      proposalGroup={changeGroup('approved')}
      messageId={42}
      canAct
      onEditProposalGroupItem={edit}
    />
  )
  expect(screen.getByRole('button', { name: 'Category: 餐饮' })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: 'Category: 餐饮' }))
  expect(screen.queryByRole('textbox', { name: 'Search categories' })).not.toBeInTheDocument()
  expect(edit).not.toHaveBeenCalled()
})

it('blocks approval during a pill save and reports a rejected edit without changing the snapshot', async () => {
  let rejectSave!: (error: Error) => void
  const edit = vi.fn(
    () =>
      new Promise<void>((_, reject) => {
        rejectSave = reject
      })
  )
  const approve = vi.fn()
  render(
    <ToolPermissionCard
      proposalGroup={changeGroup()}
      messageId={42}
      canAct
      onEditProposalGroupItem={edit}
      onApproveProposalGroup={approve}
    />
  )
  fireEvent.click(screen.getByRole('button', { name: 'Category: 餐饮' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Search categories' }), {
    target: { value: '社交' },
  })
  fireEvent.click(await screen.findByRole('button', { name: '社交' }))
  expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
  expect(screen.getByRole('button', { name: 'Category: 餐饮' })).toBeDisabled()
  rejectSave(new Error('This proposal changed while you were editing.'))
  await waitFor(() =>
    expect(toast.error).toHaveBeenCalledWith('This proposal changed while you were editing.')
  )
  expect(screen.getByRole('button', { name: 'Category: 餐饮' })).toBeEnabled()
  expect(approve).not.toHaveBeenCalled()
})
