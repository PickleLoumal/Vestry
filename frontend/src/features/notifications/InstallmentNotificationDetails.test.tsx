import { act, fireEvent, render, screen, within, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'
import type { Notification } from '@/shared/api/generated/model'
import InstallmentNotificationDetails from './InstallmentNotificationDetails'

const mocks = vi.hoisted(() => ({
  plans: vi.fn(),
  transaction: vi.fn(),
  fees: vi.fn(),
  history: vi.fn(),
  next: vi.fn(),
  retry: vi.fn(),
  categories: vi.fn(),
}))
vi.mock('@/components/installments/api', () => ({ useInstallments: mocks.plans }))
vi.mock('@/features/categories/hooks', () => ({ useCategories: mocks.categories }))
vi.mock('@/components/accounts/AccountCardThumbnail', () => ({
  AccountCardThumbnail: () => <span />,
}))
vi.mock('@/components/transactions/api', () => ({
  useTransactionAccounts: () => ({
    data: { source_accounts: [{ id: 'account', name: 'Visa' }] },
    isPending: false,
  }),
  useTransactionsInfiniteList: mocks.history,
  useTransactionsList: mocks.fees,
  useTransaction: mocks.transaction,
}))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/pages/ChatPage/mentions/AccountMentionPill', () => ({
  AccountMentionPill: ({ mention }: { mention: { label_snapshot: string } }) => (
    <span>{mention.label_snapshot}</span>
  ),
}))
vi.mock('@/components/common/MoneyParts', () => ({
  MoneyParts: ({ amount, currency }: { amount: number; currency: string }) => (
    <span>
      {amount} {currency}
    </span>
  ),
}))

const item = {
  id: 8,
  source_id: 'plan',
  category: 'installment',
  title: 'Installment payment posted',
  body: 'Original event',
  event_key: 'installment:posted:entry',
  href: '/transactions?transaction_id=entry',
  occurred_at: '2026-09-01T14:38:00Z',
  read_at: null,
} as Notification
const plan = {
  id: 'plan',
  name: 'Kyoto',
  currency: 'HKD',
  account_id: 'account',
  status: 'active',
  installments_paid: 1,
  installments_total: 2,
  remaining_amount: 112,
  paid_amount: 111,
  repayment_total: 223,
  principal_total: 200,
  fee_total: 23,
  frequency: 'monthly',
  auto_post: true,
  next_due_date: '2026-10-16',
  schedule: [
    { sequence: 1, due_date: '2026-09-16', total: 111, principal: 100, fee: 11, currency: 'HKD' },
    { sequence: 2, due_date: '2026-10-16', total: 112, principal: 100, fee: 12, currency: 'HKD' },
  ],
}
const entry = {
  id: 'entry',
  amount: 95,
  currency: 'USD',
  original_amount: 100,
  original_currency: 'HKD',
  source_account_id: 'account',
  source_account: 'Visa',
  date: '2026-09-16',
  installment_kind: 'charge',
  installment_payment_number: 1,
  installment_payments_total: 2,
  description: 'Kyoto',
}
const show = (notification = item) =>
  render(
    <MemoryRouter>
      <InstallmentNotificationDetails item={notification} />
    </MemoryRouter>
  )
beforeEach(() => {
  vi.clearAllMocks()
  mocks.plans.mockReturnValue({ data: { items: [plan] }, isPending: false, refetch: mocks.retry })
  mocks.categories.mockReturnValue({ data: { items: [] }, isPending: false })
  mocks.transaction.mockReturnValue({ data: entry, isPending: false })
  mocks.fees.mockReturnValue({ data: { transactions: [] }, isPending: false })
  mocks.history.mockReturnValue({
    data: {
      pages: [
        {
          transactions: [
            entry,
            { ...entry, id: 'fee', installment_kind: 'fee', original_amount: 11 },
          ],
        },
      ],
    },
    isPending: false,
    hasNextPage: false,
    fetchNextPage: mocks.next,
  })
})
it('keeps the payment snapshot visible and offers a read-only retry after a transaction failure', () => {
  const retry = vi.fn()
  mocks.transaction.mockReturnValue({
    isPending: false,
    isError: true,
    isFetching: false,
    refetch: retry,
  })
  const rendered = show({ ...item, payment_amount: 100, payment_currency: 'HKD' })
  expect(screen.getByRole('alert')).toHaveTextContent('Could not load transaction details.')
  expect(
    within(screen.getByRole('region', { name: 'Posted installment' })).getByText('100 HKD')
  ).toBeInTheDocument()
  expect(rendered.container.querySelector('[data-notification-detail-loading]')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Retry transaction' }))
  expect(retry).toHaveBeenCalledOnce()
})
it('separates the original-currency posted principal from the current full schedule', () => {
  show()
  const receipt = screen.getByRole('region', { name: 'Posted installment' })
  expect(within(receipt).getByText('100 HKD')).toBeInTheDocument()
  expect(within(receipt).getByText('Principal posted')).toBeInTheDocument()
  expect(within(receipt).queryByText('95 USD')).not.toBeInTheDocument()
  const timeline = screen.getByRole('region', { name: 'Installment schedule' })
  expect(
    within(timeline).getByRole('progressbar', { name: 'Installment progress' })
  ).toHaveAttribute('aria-valuenow', '50')
  expect(within(timeline).getAllByRole('listitem')).toHaveLength(2)
  expect(
    within(timeline)
      .getAllByRole('listitem')
      .map((row) => within(row).getByText(/^#\d+$/).textContent)
  ).toEqual(['#2', '#1'])
  expect(within(timeline).getByLabelText('Recorded')).toBeInTheDocument()
  expect(within(timeline).getByLabelText('Scheduled')).toBeInTheDocument()
  const latestPeriod = within(timeline).getAllByRole('listitem')[0]
  expect(within(latestPeriod).getByText('100 HKD')).toBeInTheDocument()
  expect(within(latestPeriod).getByLabelText('Fee')).toHaveTextContent('+12 HKD')
  expect(within(latestPeriod).queryByText('112 HKD')).not.toBeInTheDocument()
  expect(screen.queryByText('Recorded')).not.toBeInTheDocument()
})
it('does not mount or request removed plan activity', () => {
  show()
  expect(mocks.history).not.toHaveBeenCalled()
  expect(screen.queryByRole('region', { name: 'Plan activity' })).not.toBeInTheDocument()
})
it('shows amount-tree property tooltips on hover and keyboard focus', async () => {
  show()
  const amounts = screen.getByRole('region', { name: 'Amounts' })
  for (const label of ['Total', 'Principal', 'Fees']) {
    const icon = within(amounts).getByLabelText(`${label} property`)
    expect(icon).toHaveAttribute('tabindex', '0')
    fireEvent.pointerEnter(icon)
    expect(await screen.findByRole('tooltip')).toHaveTextContent(label)
    fireEvent.pointerLeave(icon)
    await waitFor(() => expect(screen.queryByRole('tooltip')).not.toBeInTheDocument())
    // Keyboard focus must not depend on pointer interactions in an earlier test.
    fireEvent.keyDown(document, { key: 'Tab' })
    act(() => icon.focus())
    expect(await screen.findByRole('tooltip')).toHaveTextContent(label)
    act(() => icon.blur())
    await waitFor(() => expect(screen.queryByRole('tooltip')).not.toBeInTheDocument())
  }
})
it('shows plan account and full category hierarchy through the shared property rows', () => {
  mocks.plans.mockReturnValue({ data: { items: [{ ...plan, category_id: 'travel' }] } })
  mocks.categories.mockReturnValue({
    data: {
      items: [
        { id: 'other', name: 'Wrong category', full_path: 'Wrong category' },
        { id: 'travel', name: 'Travel', full_path: 'Lifestyle / Travel' },
      ],
    },
  })
  show()
  const properties = screen.getByRole('region', { name: 'Properties' })
  expect(within(properties).getByLabelText('Account property')).toBeInTheDocument()
  expect(within(properties).getByText('Visa')).toBeVisible()
  expect(within(properties).getByText('Monthly')).toBeVisible()
  expect(within(properties).getByText('Auto-post on')).toBeVisible()
  const amounts = screen.getByRole('region', { name: 'Amounts' })
  expect(within(amounts).getByLabelText('Remaining property')).toBeInTheDocument()
  for (const label of ['Total', 'Principal', 'Fees']) {
    expect(
      within(amounts).getByLabelText(`${label} property`).querySelector('svg')
    ).toBeInTheDocument()
  }
  expect(amounts.querySelector('[data-category-marker]')).not.toBeInTheDocument()
  expect(amounts.querySelectorAll('[data-category-spine]')).toHaveLength(1)
  expect(amounts.querySelectorAll('[data-category-connector]')).toHaveLength(2)
  expect(within(amounts).queryByText('Monthly')).not.toBeInTheDocument()
  const category = screen.getByRole('region', { name: 'Category' })
  expect(within(category).getByText('Lifestyle')).toBeVisible()
  expect(within(category).getByText('Travel')).toBeVisible()
  expect(within(category).queryByText('Wrong category')).not.toBeInTheDocument()
})
it('adds the original-currency fee for this period rather than the current schedule fee', () => {
  mocks.fees.mockReturnValue({
    data: {
      transactions: [
        {
          ...entry,
          id: 'other-fee',
          installment_kind: 'fee',
          installment_payment_number: 2,
          original_amount: 30,
        },
        { ...entry, id: 'fee', installment_kind: 'fee', amount: 6, original_amount: 7 },
      ],
    },
  })
  show()
  const receipt = screen.getByRole('region', { name: 'Posted installment' })
  expect(receipt).toHaveTextContent('100 HKD+ 7 HKD fee')
  expect(within(receipt).queryByText('11 HKD')).not.toBeInTheDocument()
  expect(mocks.fees).toHaveBeenCalledWith(
    expect.objectContaining({
      installmentId: 'plan',
      startDate: entry.date,
      endDate: entry.date,
      enabled: true,
    })
  )
})
it('does not add a fee again when the notification itself points to a fee entry', () => {
  mocks.transaction.mockReturnValue({
    data: { ...entry, installment_kind: 'fee', original_amount: 7 },
  })
  show()
  expect(mocks.fees).toHaveBeenCalledWith(expect.objectContaining({ enabled: false }))
  expect(screen.getByRole('region', { name: 'Posted installment' })).not.toHaveTextContent('+')
})
it('highlights only the notification period, even when later periods have been recorded', () => {
  mocks.plans.mockReturnValue({ data: { items: [{ ...plan, installments_paid: 2 }] } })
  const view = show()
  const marks = () =>
    within(screen.getByRole('region', { name: 'Installment schedule' }))
      .getAllByLabelText('Recorded')
      .map((node) => node.querySelector('svg'))
  expect(marks()[0]).toHaveClass('bg-[#939399]')
  expect(marks()[1]).toHaveClass('bg-[#40a876]')

  mocks.transaction.mockReturnValue({ data: { ...entry, installment_payment_number: 2 } })
  view.rerender(
    <MemoryRouter>
      <InstallmentNotificationDetails item={item} />
    </MemoryRouter>
  )
  expect(marks()[0]).toHaveClass('bg-[#d5ac45]')
  expect(marks()[1]).toHaveClass('bg-[#939399]')
  expect(screen.getByRole('progressbar').firstElementChild).toHaveClass('bg-[#d5ac45]')
  expect(
    screen.getByRole('region', { name: 'Posted installment' }).querySelector('svg')
  ).toHaveClass('bg-[#d5ac45]')
  expect(view.container.querySelector('[class*="bg-[#40a876]"]')).not.toBeInTheDocument()
})
it('keeps the notification when the plan was deleted and never substitutes another plan', () => {
  mocks.plans.mockReturnValue({ data: { items: [{ ...plan, id: 'other', name: 'Other plan' }] } })
  show()
  expect(screen.getByText('This installment plan is no longer available.')).toBeInTheDocument()
  expect(screen.queryByText('Other plan')).not.toBeInTheDocument()
})
it('does not invent amounts or dates from the current plan for an unavailable old entry', () => {
  mocks.transaction.mockReturnValue({ isError: true, refetch: mocks.retry })
  show()
  const receipt = screen.getByRole('region', { name: 'Posted installment' })
  expect(within(receipt).getByText('Original event')).toBeInTheDocument()
  expect(within(receipt).queryByText('112 HKD')).not.toBeInTheDocument()
})
it('marks pending plan data for the existing readiness boundary', () => {
  mocks.plans.mockReturnValue({ isPending: true })
  const { container } = show()
  expect(container.querySelector('[data-notification-detail-loading]')).toBeInTheDocument()
})
it('does not claim cancelled future periods are recorded', () => {
  mocks.plans.mockReturnValue({ data: { items: [{ ...plan, status: 'cancelled' }] } })
  show()
  expect(screen.getByLabelText('Cancelled')).toBeInTheDocument()
  expect(screen.queryByText('Next due')).not.toBeInTheDocument()
})
