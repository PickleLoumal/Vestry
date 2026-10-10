import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TransactionCard } from './TransactionCard'

const deleteTransaction = vi.hoisted(() => vi.fn())
vi.mock('./api', () => ({
  useDeleteTransaction: () => ({ mutateAsync: deleteTransaction }),
}))

vi.mock('../subscriptions/SubscriptionBrandMark', () => ({
  SubscriptionBrandMark: () => <span data-subscription-brand-mark />,
}))

describe('TransactionCard category identity', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    deleteTransaction.mockReset()
  })

  it('deletes a reconciliation after confirmation without enabling edits', async () => {
    const onEdit = vi.fn()
    const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
    vi.stubGlobal('confirm', confirm)
    deleteTransaction.mockResolvedValue({ success: true })
    render(
      <TransactionCard
        transaction={{
          id: 'tx-reconciliation',
          type: 'transfer',
          entry_kind: 'reconciliation',
          amount: 200,
          currency: 'HKD',
          amount_base: 200,
          reporting_currency: 'HKD',
          source_account: 'Reconciliation',
          destination_account: 'Cash account',
          date: '2026-09-13',
          description: 'Balance reconciliation',
        }}
        onEdit={onEdit}
      />
    )

    expect(screen.queryByRole('button', { name: 'Edit transaction' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByText('Balance reconciliation'))
    expect(onEdit).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete transaction' }))
    expect(deleteTransaction).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete transaction' }))
    expect(deleteTransaction).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'tx-reconciliation' }))
  })

  it('renders the resolved category icon on the light-blue rounded-square mark', () => {
    const { container } = render(
      <TransactionCard
        transaction={{
          id: 'tx-category-mark',
          type: 'expense',
          amount: 68,
          currency: 'HKD',
          amount_base: 68,
          reporting_currency: 'HKD',
          description: 'Coffee',
          date: '2026-08-25',
          source_account: 'HSBC',
          source_account_id: 'acc-1',
          destination_account: '',
          destination_account_id: null,
          category_name: 'Dining',
          tags: [],
        }}
      />
    )

    const categoryMark = container.querySelector('[data-transaction-category-mark]')
    expect(categoryMark).toHaveClass('size-6', 'rounded-md', 'bg-transaction-icon-surface')
    expect(categoryMark?.querySelector('svg')).toHaveClass('text-sky-ink')
    expect(categoryMark?.querySelector('svg')).toHaveAttribute('width', '12')
  })

  it.each([
    ['transfer', 'transfer', { type: 'transfer' }, 'bg-blue-soft', 'text-blue-ink'],
    [
      'FX exchange',
      'transfer',
      { type: 'expense', entry_kind: 'fx_exchange' },
      'bg-blue-soft',
      'text-blue-ink',
    ],
    [
      'reconciliation',
      'reconciliation',
      { type: 'expense', entry_kind: 'reconciliation' },
      'bg-amber-soft',
      'text-amber-ink',
    ],
    [
      'installment charge',
      'installment',
      { type: 'expense', entry_kind: 'installment_charge' },
      'bg-purple-soft',
      'text-purple-ink',
    ],
    [
      'installment adjustment',
      'installment_adjustment',
      { type: 'expense', entry_kind: 'installment_adjustment', installment_kind: 'adjustment' },
      'bg-blue-soft',
      'text-blue-ink',
    ],
  ] as const)(
    'renders the %s mark in the shared rounded-square geometry',
    (label, markKind, variant, bg, ink) => {
      const { container } = render(
        <TransactionCard
          transaction={{
            id: `tx-${label}`,
            amount: 68,
            currency: 'HKD',
            amount_base: 68,
            reporting_currency: 'HKD',
            description: label,
            date: '2026-08-25',
            source_account: 'HSBC',
            source_account_id: 'acc-1',
            destination_account: label === 'transfer' ? 'Savings' : '',
            destination_account_id: label === 'transfer' ? 'acc-2' : null,
            category_name: null,
            tags: [],
            ...variant,
          }}
        />
      )

      const mark = container.querySelector(`[data-transaction-special-mark="${markKind}"]`)
      expect(mark).toHaveClass('size-6', 'rounded-md', bg, ink)
      expect(mark?.querySelector('svg')).toHaveAttribute('width', '12')
    }
  )
})
