import { MemoryRouter, useLocation } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import type { Notification, SubscriptionResponse } from '@/shared/api/generated/model'
import { SubscriptionNotificationDetails } from './SubscriptionNotificationDetails'
const { update, success, transaction } = vi.hoisted(() => ({
  update: vi.fn(async () => ({ active: false, version: 8 })),
  success: vi.fn<(...args: unknown[]) => number>(() => 1),
  transaction: vi.fn(),
}))
vi.mock('sonner', () => ({ toast: { success, error: vi.fn(), dismiss: vi.fn() } }))
function Location() {
  const location = useLocation()
  return <output>{location.pathname + location.search}</output>
}
vi.mock('@/components/subscriptions/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/components/subscriptions/api')>()),
  useUpdateSubscription: () => ({ mutateAsync: update, isPending: false, isSuccess: false }),
}))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/components/transactions/api', () => ({
  useTransaction: transaction,
  useTransactionsInfiniteList: () => ({ data: { pages: [] }, isPending: false }),
  useTransactionAccounts: () => ({
    data: {
      source_accounts: [
        { id: 'paid-card', name: 'HSBC Visa', card_network: 'visa', card_last4: '1234' },
      ],
    },
  }),
}))
beforeEach(() => {
  vi.clearAllMocks()
  transaction.mockReturnValue({
    data: { source_account_id: 'paid-card', source_account: 'HSBC Visa' },
  })
})
it('keeps the notification snapshot visible and offers a read-only retry after a transaction failure', () => {
  const retry = vi.fn()
  transaction.mockReturnValue({ isError: true, isPending: false, isFetching: false, refetch: retry })
  const item = {
    title: 'Subscription payment',
    href: '/transactions?transaction_id=tx',
    payment_amount: 68,
    payment_currency: 'HKD',
    payment_date: '2026-10-13',
  } as Notification
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const rendered = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SubscriptionNotificationDetails item={item} />
      </MemoryRouter>
    </QueryClientProvider>
  )
  expect(screen.getByRole('heading', { name: 'Subscription payment' })).toBeInTheDocument()
  expect(screen.getByRole('alert')).toHaveTextContent('Could not load transaction details.')
  expect(screen.queryByRole('button', { name: 'Account HSBC Visa' })).not.toBeInTheDocument()
  expect(rendered.container.querySelector('[data-notification-detail-loading]')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Retry transaction' }))
  expect(retry).toHaveBeenCalledOnce()
  expect(update).not.toHaveBeenCalled()
  client.clear()
})
it('shows the actual payment account mention and pauses with the current version', async () => {
  const item = {
    title: 'Unknown subscription',
    href: '/transactions?transaction_id=tx',
    payment_amount: 68,
    payment_currency: 'HKD',
    payment_date: '2026-10-13',
  } as Notification
  const subscription = {
    id: 'subscription',
    name: 'Unknown subscription',
    version: 7,
    active: true,
    account_id: 'new-card',
  } as SubscriptionResponse
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (active: boolean) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Location />
        <SubscriptionNotificationDetails item={item} subscription={{ ...subscription, active }} />
      </MemoryRouter>
    </QueryClientProvider>
  )
  const { rerender } = render(view(true))
  expect(screen.getByRole('button', { name: 'Account HSBC Visa' })).toHaveAttribute(
    'data-account-mention-id',
    'paid-card'
  )
  fireEvent.click(screen.getByRole('button', { name: 'Pause subscription' }))
  await waitFor(() =>
    expect(update).toHaveBeenCalledWith({
      id: 'subscription',
      expected_version: 7,
      active: false,
      as_of: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
    })
  )
  const options = success.mock.calls[0][1] as { action: React.ReactNode; cancel: React.ReactNode }
  render(
    <MemoryRouter>
      {options.action}
      {options.cancel}
    </MemoryRouter>
  )
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  await waitFor(() =>
    expect(update).toHaveBeenLastCalledWith({
      id: 'subscription',
      expected_version: 8,
      active: true,
      as_of: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
    })
  )
  fireEvent.click(screen.getByRole('button', { name: 'View' }))
  expect(screen.getByText('/subscriptions?subscription_id=subscription')).toBeInTheDocument()
  rerender(view(false))
  expect(screen.getByRole('button', { name: 'Subscription paused' })).toBeDisabled()
})
