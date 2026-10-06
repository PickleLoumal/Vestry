import { toastIcons } from '@/components/ui/toast-icons'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { QueryClient } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  deleteCategory: vi.fn(),
  undoTransaction: vi.fn(),
  undoUpdate: vi.fn(),
  invalidate: vi.fn(),
  success: vi.fn(),
  error: vi.fn(),
  dismiss: vi.fn(),
}))

vi.mock('@/features/categories/api', () => ({ deleteCategory: mocks.deleteCategory }))
vi.mock('@/components/transactions/api', () => ({
  invalidateLedgerDerivedQueries: mocks.invalidate,
  undoCreatedTransaction: mocks.undoTransaction,
  undoUpdatedTransaction: mocks.undoUpdate,
}))
vi.mock('sonner', () => ({ toast: { success: mocks.success, error: mocks.error, dismiss: mocks.dismiss } }))

import { showApprovedProposalToast } from '../proposalOutcomeToast'

function approvedCategory(name: string, fullPath: string): ProposalGroupView {
  return {
    group_id: 'category-1',
    kind: 'category_change',
    status: 'approved',
    title: 'Category change',
    summary: '',
    version: 2,
    items: [
      {
        item_id: 'item-1',
        display_order: 1,
        action_type: 'category_change',
        status: 'approved',
        execution_result: { category: { id: 'category-created' } },
        current_revision: {
          revision_id: 'revision-1',
          summary: '',
          payload: { change: { action: 'create', name } },
          details: { after: { name, full_path: fullPath } },
          impact_snapshot: {},
          status: 'approved',
        },
      },
    ],
  }
}

describe('proposal outcome notification', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.deleteCategory.mockResolvedValue(undefined)
    mocks.undoTransaction.mockResolvedValue(undefined)
    mocks.undoUpdate.mockResolvedValue(undefined)
    mocks.invalidate.mockResolvedValue(undefined)
  })

  it('opens the created card from its execution receipt in Quick View', async () => {
    const group = approvedCategory('unused', 'unused')
    group.kind = 'account_change'
    group.items[0].current_revision.payload = { action: 'create' }
    group.items[0].current_revision.details = { account_name: 'HSBC Visa' }
    group.items[0].execution_result = { account: { id: 'created-card' } }
    const navigate = vi.fn()
    const openAccount = vi.fn().mockResolvedValue(undefined)
    showApprovedProposalToast(group, navigate, new QueryClient(), openAccount)

    expect(mocks.success).toHaveBeenCalledWith('Card added', expect.objectContaining({ description: 'HSBC Visa' }))
    mocks.success.mock.calls[0][1].action.props.onClick()
    await vi.waitFor(() => expect(openAccount).toHaveBeenCalledWith('created-card'))
    expect(navigate).not.toHaveBeenCalled()
  })

  it('does not offer a preview for a removed card', () => {
    const group = approvedCategory('unused', 'unused')
    group.kind = 'account_change'
    group.items[0].current_revision.payload = { action: 'delete', account_id: 'removed-card' }
    showApprovedProposalToast(group, vi.fn(), new QueryClient(), vi.fn())
    expect(mocks.success.mock.calls[0][0]).toBe('Card removed')
    expect(mocks.success.mock.calls[0][1].action).toBeUndefined()
  })

  it('names the created child category and offers a real View and Undo', async () => {
    const navigate = vi.fn()
    showApprovedProposalToast(
      approvedCategory('数码', '购物 / 数码'),
      navigate,
      new QueryClient()
    )

    expect(mocks.success).toHaveBeenCalledWith(
      'Category added',
      expect.objectContaining({ description: '购物 / 数码' })
    )
    const options = mocks.success.mock.calls[0][1]
    expect(options.cancel.props).toMatchObject({ size: 'xs', variant: 'outline', className: 'ml-auto' })
    expect(options.action.props).toMatchObject({ size: 'xs', children: 'View' })
    options.action.props.onClick()
    expect(navigate).toHaveBeenCalledWith('/categories')
    options.cancel.props.onClick()
    await vi.waitFor(() => expect(mocks.success).toHaveBeenCalledWith('Category addition undone', { icon: toastIcons.undo }))
    expect(mocks.deleteCategory).toHaveBeenCalledWith('category-created')
    expect(mocks.invalidate).toHaveBeenCalledTimes(1)
  })

  it('voids only the exact created transaction revision', async () => {
    const group = approvedCategory('数码', '购物 / 数码')
    group.kind = 'transaction_batch'
    group.items[0].action_type = 'create_transaction'
    group.items[0].current_revision.payload = { description: 'Coffee' }
    group.items[0].execution_result = {
      transaction: { id: 'transaction-created', journal_entry_id: 'journal-created' },
    }
    const navigate = vi.fn()
    showApprovedProposalToast(group, navigate, new QueryClient())

    const options = mocks.success.mock.calls[0][1]
    expect(mocks.success.mock.calls[0][0]).toBe('Transaction added')
    expect(options.description).toBe('Coffee')
    options.action.props.onClick()
    expect(navigate).toHaveBeenCalledWith('/transactions?transaction_id=transaction-created')
    options.cancel.props.onClick()
    await vi.waitFor(() => expect(mocks.success).toHaveBeenCalledWith('Transaction addition undone', { icon: toastIcons.undo }))
    expect(mocks.undoTransaction).toHaveBeenCalledWith('transaction-created', 'journal-created')
  })

  it('opens the revised transaction and restores its reviewed values with the approved revision', async () => {
    const group = approvedCategory('数码', '购物 / 数码')
    group.kind = 'transaction_change'
    group.items[0].action_type = 'revise_transaction'
    group.items[0].current_revision.payload = { transaction_id: 'transaction-updated' }
    group.items[0].current_revision.details = {
      before: { description: 'Before', amount: '100' },
      after: { description: 'After', amount: '120' },
      changed_fields: ['description', 'amount'],
    }
    group.items[0].execution_result = {
      transaction: { id: 'transaction-updated', journal_entry_id: 'journal-updated' },
    }
    const navigate = vi.fn()
    showApprovedProposalToast(group, navigate, new QueryClient())

    const options = mocks.success.mock.calls[0][1]
    expect(options.description).toBe('After')
    expect(options.duration).toBe(5_000)
    options.action.props.onClick()
    expect(navigate).toHaveBeenCalledWith('/transactions?transaction_id=transaction-updated')
    options.cancel.props.onClick()
    await vi.waitFor(() => expect(mocks.success).toHaveBeenCalledWith('Transaction update undone', { icon: toastIcons.undo }))
    expect(mocks.undoUpdate).toHaveBeenCalledWith(
      'transaction-updated',
      'journal-updated',
      { description: 'Before', amount: '100' },
      ['description', 'amount']
    )
  })

  it('does not offer Undo without an exact reversible creation', () => {
    const group = approvedCategory('数码', '购物 / 数码')
    group.items[0].current_revision.payload = { change: { action: 'update' } }
    showApprovedProposalToast(group, vi.fn(), new QueryClient())
    expect(mocks.success.mock.calls[0][1].cancel).toBeUndefined()
    expect(mocks.success.mock.calls[0][1].action.props.children).toBe('View')

    mocks.success.mockClear()
    const missingReceipt = approvedCategory('探索', '探索')
    missingReceipt.items[0].execution_result = null
    showApprovedProposalToast(missingReceipt, vi.fn(), new QueryClient())
    expect(mocks.success.mock.calls[0][1].cancel).toBeUndefined()

    mocks.success.mockClear()
    const batch = approvedCategory('探索', '探索')
    batch.kind = 'transaction_batch'
    batch.items[0].action_type = 'create_transaction'
    batch.items[0].execution_result = {
      transaction: { id: 'tx-1', journal_entry_id: 'journal-1' },
    }
    batch.items.push({ ...batch.items[0], item_id: 'item-2' })
    showApprovedProposalToast(batch, vi.fn(), new QueryClient())
    expect(mocks.success.mock.calls[0][0]).toBe('Transactions posted')
    expect(mocks.success.mock.calls[0][1].cancel).toBeUndefined()
  })

  it('reports a failed undo without claiming the ledger changed', async () => {
    mocks.deleteCategory.mockRejectedValue(new Error('Category has a child'))
    showApprovedProposalToast(approvedCategory('数码', '购物 / 数码'), vi.fn(), new QueryClient())
    const undo = mocks.success.mock.calls[0][1].cancel
    undo.props.onClick()
    undo.props.onClick()

    await vi.waitFor(() =>
      expect(mocks.error).toHaveBeenCalledWith('Could not undo', {
        description: 'Category has a child',
      })
    )
    expect(mocks.deleteCategory).toHaveBeenCalledTimes(1)
    expect(mocks.invalidate).not.toHaveBeenCalled()
    expect(mocks.success).toHaveBeenCalledTimes(1)
  })
})
