import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import TransactionMetaEditor from './TransactionMetaEditor'
import type { TransactionResponse } from './types'

const mocks = vi.hoisted(() => ({
  update: vi.fn(),
  error: vi.fn(),
  categories: vi.fn(),
  accounts: vi.fn(),
  tags: vi.fn(),
}))
vi.mock('./api', () => ({
  useUpdateTransaction: () => ({ mutateAsync: mocks.update, isPending: false }),
  useTransactionAccounts: mocks.accounts,
}))
vi.mock('@/features/categories/hooks', () => ({ useCategories: mocks.categories }))
vi.mock('./useTransactionBusinessTags', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./useTransactionBusinessTags')>()),
  useTransactionBusinessTags: mocks.tags,
}))
vi.mock('sonner', () => ({ toast: { error: mocks.error } }))
const transaction: TransactionResponse = {
  id: 'tx1',
  date: '2026-10-21',
  type: 'expense',
  description: 'Coffee',
  amount: 78,
  currency: 'HKD',
  amount_base: 78,
  reporting_currency: 'HKD',
  original_amount: 10,
  original_currency: 'USD',
  source_account: 'Cash',
  source_account_id: 'cash',
  destination_account: '',
  category_id: 'coffee',
  tags: ['Daily Expenses', 'Trip'],
}
beforeEach(() => {
  mocks.update.mockResolvedValue({ success: true })
  mocks.categories.mockReturnValue({
    data: {
      items: [
        {
          id: 'coffee',
          name: 'Coffee',
          full_path: 'Coffee',
          is_leaf: true,
          type: 'expense',
          depth: 0,
        },
        {
          id: 'groceries',
          name: 'Groceries',
          full_path: 'Groceries',
          is_leaf: true,
          type: 'expense',
          depth: 0,
        },
      ],
    },
  })
  mocks.accounts.mockReturnValue({
    data: {
      source_accounts: [
        { id: 'cash', name: 'Cash', type: 'asset', currency_code: 'HKD' },
        { id: 'bank', name: 'Bank', type: 'asset', currency_code: 'HKD' },
      ],
      destination_accounts: [],
    },
    isPending: false,
  })
  mocks.tags.mockReturnValue({ data: { tags: [] } })
})
function editor(field: Parameters<typeof TransactionMetaEditor>[0]['field'], tx = transaction) {
  const close = vi.fn()
  render(
    <TransactionMetaEditor
      transaction={tx}
      field={field}
      open
      trigger={<button type="button">Pill</button>}
      onClose={close}
    />
  )
  return close
}
describe('transaction pill editing through shared selectors', () => {
  it('opens the existing searchable category selection and writes only the selected leaf ID', async () => {
    const close = editor('category')
    fireEvent.change(screen.getByRole('textbox', { name: 'Search categories' }), {
      target: { value: 'Groceries' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Groceries' }))
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith({ id: 'tx1', category_id: 'groceries' })
    )
    expect(close).toHaveBeenCalled()
    expect(mocks.accounts).not.toHaveBeenCalled()
    expect(mocks.tags).not.toHaveBeenCalled()
  })
  it('opens the existing account selection and changes the source account', async () => {
    editor('source')
    fireEvent.click(screen.getByRole('button', { name: /Bank/ }))
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith({ id: 'tx1', source_account_id: 'bank' })
    )
  })
  it('replaces a clicked tag while preserving other transaction tags', async () => {
    editor('tag:Daily Expenses')
    fireEvent.click(screen.getByRole('button', { name: 'Fixed' }))
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith({ id: 'tx1', tags: ['Fixed Expenses', 'Trip'] })
    )
  })
  it('edits the original amount and clears the previous FX calculation', async () => {
    editor('money')
    fireEvent.change(screen.getByRole('textbox', { name: 'Original amount' }), {
      target: { value: '12.34' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith(
        expect.objectContaining({
          id: 'tx1',
          amount: 12.34,
          currency: 'USD',
          original_amount: 12.34,
          original_currency: 'USD',
          settled_amount: null,
          executed_fx_rate: null,
        })
      )
    )
    expect(mocks.accounts).not.toHaveBeenCalled()
    expect(mocks.categories).not.toHaveBeenCalled()
  })
  it('keeps both legs when editing a cross-currency transfer', async () => {
    editor('money', {
      ...transaction,
      type: 'transfer',
      original_amount: 10,
      original_currency: 'USD',
      settled_amount: 78,
      settled_currency: 'HKD',
    })
    fireEvent.change(screen.getByRole('textbox', { name: 'Original amount' }), {
      target: { value: '20' },
    })
    fireEvent.change(screen.getByRole('textbox', { name: 'Received amount' }), {
      target: { value: '156' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(mocks.update).toHaveBeenCalledWith(
        expect.objectContaining({
          original_amount: 20,
          original_currency: 'USD',
          settled_amount: 156,
          settled_currency: 'HKD',
        })
      )
    )
  })
  it.each([
    ['category', 'Groceries', 'Search categories'],
    ['source', 'Bank', 'Search accounts'],
    ['tag:Daily Expenses', 'Fixed', 'Search tags'],
  ] as const)('keeps %s selection open on failure and allows retry', async (field, label) => {
    mocks.update.mockResolvedValueOnce({ success: false, message: 'Could not save' })
    const close = editor(field)
    fireEvent.click(screen.getByRole('button', { name: new RegExp(label) }))
    await waitFor(() => expect(mocks.error).toHaveBeenCalledWith('Could not save'))
    expect(close).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: new RegExp(label) }))
    await waitFor(() => expect(close).toHaveBeenCalledTimes(1))
  })

  it('does not submit twice while the same selection is saving', async () => {
    let complete!: (value: { success: boolean }) => void
    mocks.update.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          complete = resolve
        })
    )
    const close = editor('source')
    fireEvent.click(screen.getByRole('button', { name: /Bank/ }))
    fireEvent.click(screen.getByRole('button', { name: /Bank/ }))
    expect(mocks.update).toHaveBeenCalledTimes(1)
    expect(close).not.toHaveBeenCalled()
    await act(async () => complete({ success: true }))
    expect(close).toHaveBeenCalledTimes(1)
  })

  it('leaves a failed edit open and reports a rejected write', async () => {
    mocks.update.mockResolvedValue({ success: false, message: 'Could not save' })
    const close = editor('money')
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Could not save'))
    expect(close).not.toHaveBeenCalled()
  })
})
