import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { SubscriptionPaymentHistory } from './SubscriptionPaymentHistory'

const { history, fetchNextPage } = vi.hoisted(() => {
  const fetchNextPage = vi.fn()
  return {
    fetchNextPage,
    history: {
      data: { pages: [
        { transactions: [{ id: 'one', amount: 780, currency: 'HKD', original_amount: 100, original_currency: 'USD', source_account_id: 'card', source_account: 'Visa', date: '2026-10-13' }] },
        { transactions: [{ id: 'one', amount: 780, currency: 'HKD', original_amount: 100, original_currency: 'USD', source_account_id: 'card', source_account: 'Visa', date: '2026-10-13' }] },
      ] },
      isPending: false, isError: false, isFetchNextPageError: false, hasNextPage: true, isFetching: false,
      fetchNextPage, refetch: vi.fn(),
    },
  }
})
vi.mock('@/components/transactions/api', () => ({
  useTransactionsInfiniteList: () => history,
  useTransactionAccounts: () => ({ data: { source_accounts: [] } }),
}))
vi.mock('@/pages/ChatPage/mentions/AccountMentionPill', () => ({
  AccountMentionPill: ({ mention }: { mention: { id: string; label_snapshot: string } }) => <button data-account-id={mention.id}>{mention.label_snapshot}</button>,
}))
it('shows historical currency and account, deduplicates page boundaries and retries without hiding history', () => {
  const { rerender } = render(<SubscriptionPaymentHistory subscriptionId="subscription" />)
  expect(screen.getAllByRole('listitem')).toHaveLength(1)
  expect(screen.getByText('USD')).toBeInTheDocument()
  expect(screen.queryByText('HKD')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Visa' })).toHaveAttribute('data-account-id', 'card')
  expect(document.querySelector('time')).toHaveAttribute('datetime', '2026-10-13')
  fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
  expect(fetchNextPage).toHaveBeenCalledTimes(1)
  history.isError = true
  history.isFetchNextPageError = true
  rerender(<SubscriptionPaymentHistory subscriptionId="subscription" />)
  expect(screen.getAllByRole('listitem')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
  expect(fetchNextPage).toHaveBeenCalledTimes(2)
})
