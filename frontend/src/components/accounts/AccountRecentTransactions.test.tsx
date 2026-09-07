import type { TransactionResponse } from '@/components/transactions/types'
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AccountRecentTransactions } from './AccountRecentTransactions'

const query = vi.hoisted(() => vi.fn())
vi.mock('@/components/transactions/api', () => ({ useTransactionsList: query }))

const transaction: TransactionResponse = {
  id: 'tx-1',
  type: 'expense',
  amount: 20,
  currency: 'HKD',
  amount_base: 20,
  reporting_currency: 'HKD',
  description: 'Coffee',
  date: '2026-09-05',
  source_account: 'Card',
  source_account_id: 'card',
  destination_account: '',
}
beforeEach(() => query.mockReset())

describe('Account recent transactions', () => {
  it('requests only the latest three for the selected account and renders real dates and MoneyParts', () => {
    query.mockReturnValue({ data: { transactions: [transaction] } })
    const { rerender } = render(<AccountRecentTransactions accountId="card" />)
    expect(query).toHaveBeenLastCalledWith({ accountId: 'card', page: 1, limit: 3 })
    expect(screen.getByText('Coffee')).toBeInTheDocument()
    expect(screen.getByText('2026-09-05')).toHaveAttribute('datetime', '2026-09-05')
    expect(screen.getByLabelText('-20.00 HKD')).toHaveClass('proportional-nums')
    rerender(<AccountRecentTransactions accountId="other" />)
    expect(query).toHaveBeenLastCalledWith({ accountId: 'other', page: 1, limit: 3 })
  })

  it('uses sent/received FX legs relative to the selected account and includes income', () => {
    const transfer = {
      ...transaction,
      type: 'transfer',
      destination_account_id: 'recipient',
      original_amount: 100,
      original_currency: 'USD',
      settled_amount: 780,
      settled_currency: 'HKD',
    }
    query.mockReturnValue({ data: { transactions: [transfer] } })
    const { rerender } = render(<AccountRecentTransactions accountId="card" />)
    expect(screen.getByLabelText('-100.00 USD')).toBeInTheDocument()
    rerender(<AccountRecentTransactions accountId="recipient" />)
    expect(screen.getByLabelText('+780.00 HKD')).toBeInTheDocument()
    query.mockReturnValue({ data: { transactions: [{ ...transaction, type: 'income' }] } })
    rerender(<AccountRecentTransactions accountId="card" />)
    expect(screen.getByLabelText('+20.00 HKD')).toBeInTheDocument()
  })

  it('distinguishes loading, empty and retryable failure', () => {
    query.mockReturnValue({ isPending: true })
    const { rerender } = render(<AccountRecentTransactions accountId="card" />)
    expect(screen.getByRole('status')).toHaveTextContent('Loading')
    query.mockReturnValue({ data: { transactions: [] } })
    rerender(<AccountRecentTransactions accountId="card" />)
    expect(screen.getByText('No transactions yet.')).toBeInTheDocument()
    const refetch = vi.fn()
    query.mockReturnValue({ isError: true, refetch })
    rerender(<AccountRecentTransactions accountId="card" />)
    expect(screen.getByRole('alert')).toHaveTextContent('Unable to load')
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(refetch).toHaveBeenCalledOnce()
  })
})

describe('Account recent transaction layout', () => {
  it('retains the reserved panel across loading, empty and error states', () => {
    query.mockReturnValue({ isPending: true })
    const { container, rerender } = render(<AccountRecentTransactions accountId="card" />)
    const panel = container.querySelector('.account-card-recent-panel')
    expect(panel).toHaveAttribute('aria-busy', 'true')
    expect(panel?.querySelector('.account-card-recent-rows')?.children).toHaveLength(3)
    expect(screen.getByRole('status')).toHaveTextContent('Loading transactions')
    query.mockReturnValue({ isPending: false, data: { transactions: [] } })
    rerender(<AccountRecentTransactions accountId="card" />)
    expect(container.querySelector('.account-card-recent-panel')).toBe(panel)
    expect(panel).toHaveAttribute('aria-busy', 'false')
    expect(panel).toHaveTextContent('No transactions yet.')
    query.mockReturnValue({ isPending: false, isError: true, refetch: vi.fn() })
    rerender(<AccountRecentTransactions accountId="card" />)
    expect(container.querySelector('.account-card-recent-panel')).toBe(panel)
    expect(screen.getByRole('alert')).toHaveTextContent('Unable to load transactions.')
    expect(query).toHaveBeenCalledWith({ accountId: 'card', page: 1, limit: 3 })
  })
})
