import { setAccountCardArt } from '@/components/accounts/accountCardArt'
import { CARD_ARTWORK } from '@/components/accounts/card-art/catalogue'
import { useInstallments } from '@/components/installments/api'
import { useSubscriptions } from '@/components/subscriptions/api'
import { buildSubscriptionFixture } from '@/components/subscriptions/testFixtures'
import { useReadPaymentOccurrencesLedgersPaymentOccurrencesGet } from '@/shared/api/generated/endpoints/ledgers/ledgers'
import type { InstallmentResponse, LedgerPaymentOccurrenceItem } from '@/shared/api/generated/model'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OverviewSidebar } from './OverviewSidebar'
import { overviewPaymentsFromOccurrences, upcomingOverviewPayments } from './overviewPayments'

vi.mock('@/components/installments/api', () => ({ useInstallments: vi.fn() }))
vi.mock('@/components/subscriptions/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/components/subscriptions/api')>()),
  useSubscriptions: vi.fn(),
}))
vi.mock('@/shared/api/generated/endpoints/ledgers/ledgers', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/generated/endpoints/ledgers/ledgers')>()),
  useReadPaymentOccurrencesLedgersPaymentOccurrencesGet: vi.fn(),
}))
vi.mock('@/components/subscriptions/ledger', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/components/subscriptions/ledger')>()),
  useSubscriptionChargeStats: () => ({ stats: null }),
}))
vi.mock('@/components/transactions/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/components/transactions/api')>()),
  useTransactionAccounts: () => ({ data: { source_accounts: [] } }),
}))
vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({ data: { items: [] } }),
}))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))

const INSTALLMENT: InstallmentResponse = {
  id: 'plan_1',
  name: 'Laptop',
  amount_basis: 'repayment_total',
  amount: 3013.59,
  fee_basis: 'none',
  currency: 'HKD',
  frequency: 'monthly',
  installments_total: 6,
  installments_paid: 5,
  repayment_total: 3013.59,
  principal_total: 3013.59,
  fee_total: 0,
  fee_per_period: 0,
  regular_payment_amount: 502.27,
  final_payment_amount: 502.24,
  settled_amount: 2511.35,
  remaining_amount: 502.24,
  start_date: '2026-05-06',
  next_due_date: '2026-10-06',
  account_id: 'account_1',
  progress_basis: 'posted_transactions',
  contract_version: 2,
  status: 'active',
  auto_post: false,
  exclude_from_budget: false,
  exclude_from_ei: false,
}
const SUBSCRIPTION = buildSubscriptionFixture({
  id: 'spotify',
  name: 'Spotify',
  amount: 38,
  next_due_date: '2026-11-06',
})
const INSTALLMENT_OCCURRENCE: LedgerPaymentOccurrenceItem = {
  source_type: 'installment',
  source_id: INSTALLMENT.id,
  name: INSTALLMENT.name,
  occurrence_date: '2026-10-06',
  amount: 502.24,
  currency: 'HKD',
  account_id: INSTALLMENT.account_id,
  status: 'due',
  payment_number: 6,
  installments_total: 6,
}
const SUBSCRIPTION_OCCURRENCE: LedgerPaymentOccurrenceItem = {
  source_type: 'subscription',
  source_id: SUBSCRIPTION.id,
  name: SUBSCRIPTION.name,
  occurrence_date: '2026-10-06',
  amount: 35,
  currency: 'HKD',
  account_id: SUBSCRIPTION.account_id,
  status: 'posted',
}

function setInstallments(items = [INSTALLMENT], isLoading = false, isError = false) {
  vi.mocked(useInstallments).mockReturnValue({
    data: isLoading || isError ? undefined : { items, total: items.length },
    isLoading,
    isError,
  } as ReturnType<typeof useInstallments>)
}

function setOccurrences(items: LedgerPaymentOccurrenceItem[], isError = false) {
  vi.mocked(useReadPaymentOccurrencesLedgersPaymentOccurrencesGet).mockReturnValue({
    data: isError
      ? undefined
      : {
          items,
          count: items.length,
          start_date: '2026-10-01',
          end_date: '2026-10-31',
          as_of: '2026-10-06',
        },
    isLoading: false,
    isError,
  } as ReturnType<typeof useReadPaymentOccurrencesLedgersPaymentOccurrencesGet>)
}

describe('overview payment projection', () => {
  it('returns every upcoming payment in date order and uses the final remainder', () => {
    const subscriptions = Array.from({ length: 6 }, (_, index) =>
      buildSubscriptionFixture({
        id: `sub_${index}`,
        next_due_date: `2026-10-${10 + index}`,
      })
    )
    const payments = upcomingOverviewPayments(subscriptions, [INSTALLMENT])
    expect(payments).toHaveLength(7)
    expect(payments[0]).toMatchObject({ kind: 'installment', paymentNumber: 6, amount: 502.24 })
    expect(payments.map((item) => item.paymentDate)).toEqual([
      '2026-10-06',
      '2026-10-10',
      '2026-10-11',
      '2026-10-12',
      '2026-10-13',
      '2026-10-14',
      '2026-10-15',
    ])
  })

  it('uses the persisted period total when a schedule is provided', () => {
    const schedule = [
      {
        sequence: 6,
        due_date: '2026-10-06',
        total: 501.99,
        principal: 500,
        fee: 1.99,
        currency: 'USD',
        progress: 'scheduled' as const,
      },
    ]
    expect(upcomingOverviewPayments([], [{ ...INSTALLMENT, schedule }])[0]).toMatchObject({
      amount: 501.99,
      currency: 'USD',
      paymentDate: '2026-10-06',
    })
  })

  it('excludes inactive or exhausted plans and plans without a known next payment', () => {
    const plans: InstallmentResponse[] = [
      ...(['completed', 'cancelled', 'needs_repair'] as const).map((status) => ({
        ...INSTALLMENT,
        status,
      })),
      { ...INSTALLMENT, installments_paid: 6 },
      { ...INSTALLMENT, next_due_date: null },
      { ...INSTALLMENT, final_payment_amount: null },
    ]
    expect(upcomingOverviewPayments([], plans)).toEqual([])
  })

  it('preserves posted dates and amounts even after completion and keeps source IDs distinct', () => {
    const subscription = { ...SUBSCRIPTION, id: INSTALLMENT.id }
    const payments = overviewPaymentsFromOccurrences(
      [subscription],
      [
        {
          ...INSTALLMENT,
          status: 'completed',
          installments_paid: 6,
          next_due_date: null,
        },
      ],
      [
        { ...INSTALLMENT_OCCURRENCE, status: 'posted' },
        { ...SUBSCRIPTION_OCCURRENCE, source_id: INSTALLMENT.id },
      ]
    )
    expect(payments).toHaveLength(2)
    expect(payments).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ kind: 'installment', amount: 502.24, paymentNumber: 6 }),
        expect.objectContaining({ kind: 'subscription', amount: 35 }),
      ])
    )
  })
})

describe('overview subscription and installment calendar', () => {
  beforeEach(() => {
    setAccountCardArt(INSTALLMENT.account_id, CARD_ARTWORK[0].id)
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-10-06T04:00:00Z'))
    vi.mocked(useSubscriptions).mockReturnValue({
      data: { items: [SUBSCRIPTION], total: 1 },
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useSubscriptions>)
    setInstallments()
    setOccurrences([SUBSCRIPTION_OCCURRENCE, INSTALLMENT_OCCURRENCE])
  })
  afterEach(() => {
    vi.useRealTimers()
    setAccountCardArt(INSTALLMENT.account_id, null)
  })

  it('previews six payments, reveals the remainder, and resets when selecting a date', () => {
    const subscriptions = Array.from({ length: 7 }, (_, index) =>
      buildSubscriptionFixture({
        id: `sub_${index}`,
        name: `Service ${index}`,
        next_due_date: `2026-10-${20 + index}`,
      })
    )
    vi.mocked(useSubscriptions).mockReturnValue({
      data: { items: subscriptions, total: subscriptions.length },
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useSubscriptions>)
    setOccurrences([INSTALLMENT_OCCURRENCE])
    render(<OverviewSidebar baseCurrency="HKD" stacked />)
    const region = screen.getByRole('region', { name: 'Upcoming payments' })
    expect(within(region).getAllByRole('listitem')).toHaveLength(6)
    expect(within(region).getAllByRole('listitem', { hidden: true })).toHaveLength(8)
    expect(
      screen.queryByRole('button', { name: 'Preview Service 6 subscription' })
    ).not.toBeInTheDocument()
    const reveal = screen.getByRole('button', { name: 'Show 2 more' })
    expect(reveal).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(reveal)
    expect(within(region).getAllByRole('listitem')).toHaveLength(8)
    fireEvent.click(screen.getByRole('button', { name: 'See less' }))
    expect(within(region).getAllByRole('listitem')).toHaveLength(6)
    fireEvent.click(screen.getByRole('button', { name: 'Show 2 more' }))

    fireEvent.click(screen.getByRole('button', { name: /6 Oct, 1 charge/ }))
    expect(within(region).getAllByRole('listitem')).toHaveLength(1)
    fireEvent.pointerDown(within(region).getByRole('grid'))
    expect(within(region).getAllByRole('listitem')).toHaveLength(1)

    fireEvent.pointerDown(document.body)
    expect(within(region).getAllByRole('listitem')).toHaveLength(6)
    fireEvent.click(screen.getByRole('button', { name: 'Show 2 more' }))
    expect(within(region).getAllByRole('listitem')).toHaveLength(8)
    expect(screen.getByRole('button', { name: 'Preview Laptop installment' })).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Preview Service 6 subscription' })
    ).toBeInTheDocument()
  })

  it('does not offer expansion for exactly six payments', () => {
    const subscriptions = Array.from({ length: 6 }, (_, index) =>
      buildSubscriptionFixture({ id: `sub_${index}`, name: `Service ${index}` })
    )
    vi.mocked(useSubscriptions).mockReturnValue({
      data: { items: subscriptions, total: subscriptions.length },
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useSubscriptions>)
    setInstallments([])
    render(<OverviewSidebar baseCurrency="HKD" stacked />)
    const region = screen.getByRole('region', { name: 'Upcoming payments' })
    expect(within(region).getAllByRole('listitem')).toHaveLength(6)
    expect(screen.queryByRole('button', { name: /Show .* more|See less/ })).not.toBeInTheDocument()
  })

  it('keeps the selected date when expanding its payments', () => {
    const subscriptions = Array.from({ length: 8 }, (_, index) =>
      buildSubscriptionFixture({ id: `sub_${index}`, name: `Service ${index}` })
    )
    vi.mocked(useSubscriptions).mockReturnValue({
      data: { items: subscriptions, total: subscriptions.length },
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useSubscriptions>)
    setOccurrences(
      subscriptions.map((subscription) => ({
        ...SUBSCRIPTION_OCCURRENCE,
        source_id: subscription.id,
      }))
    )
    render(<OverviewSidebar baseCurrency="HKD" stacked />)
    fireEvent.click(screen.getByRole('button', { name: /6 Oct, 8 charges/ }))
    const reveal = screen.getByRole('button', { name: 'Show 2 more' })
    fireEvent.pointerDown(reveal)
    fireEvent.click(reveal)
    const region = screen.getByRole('region', { name: 'Upcoming payments' })
    expect(within(region).getAllByRole('listitem')).toHaveLength(8)
    expect(
      screen.queryByRole('button', { name: 'Preview Laptop installment' })
    ).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Preview Service 7 subscription' }))
    expect(screen.getByRole('dialog', { name: /Service 7/ })).toBeInTheDocument()
  })

  it('shows both types on a date and opens the existing installment detail', () => {
    render(<OverviewSidebar baseCurrency="HKD" stacked />)
    const region = screen.getByRole('region', { name: 'Upcoming payments' })
    expect(within(region).getAllByRole('listitem')[0]).toHaveTextContent('Laptop')
    const day = screen.getByRole('button', { name: /6 Oct, 2 charges/ })
    expect(day.querySelector('[data-calendar-icons="2"]')).not.toBeNull()
    expect(day.querySelector('[data-card-thumbnail]')).toHaveAttribute(
      'data-card-art',
      CARD_ARTWORK[0].id
    )
    fireEvent.click(day)
    const installment = screen.getByRole('button', { name: 'Preview Laptop installment' })
    expect(installment).toHaveTextContent('6/6')
    expect(installment.querySelector('[data-card-thumbnail]')).toHaveAttribute(
      'data-card-art',
      CARD_ARTWORK[0].id
    )
    expect(within(installment).getByLabelText('Installment progress: 6 of 6')).toBeInTheDocument()
    expect(within(installment).getByLabelText('502.24 HKD')).toBeInTheDocument()
    const subscription = screen.getByRole('button', { name: 'Preview Spotify subscription' })
    expect(subscription).toHaveTextContent('6th, October')
    expect(within(subscription).getByLabelText('35 HKD')).toBeInTheDocument()
    fireEvent.click(installment)
    const dialog = screen.getByRole('dialog', { name: 'Laptop' })
    expect(within(dialog).getByText('Total repayment')).toBeInTheDocument()
    expect(
      within(dialog).queryByRole('button', { name: 'Edit installment' })
    ).not.toBeInTheDocument()
  })

  it('keeps an installment-only calendar interactive and resets selection on month changes', () => {
    vi.mocked(useSubscriptions).mockReturnValue({
      data: { items: [], total: 0 },
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useSubscriptions>)
    setOccurrences([INSTALLMENT_OCCURRENCE])
    render(<OverviewSidebar baseCurrency="HKD" />)
    const day = screen.getByRole('button', { name: /6 Oct, 1 charge/ })
    expect(day.closest('[aria-disabled="true"]')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /, 7 Oct, no charges/ }))
    expect(screen.queryByText('No payments on this date.')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Preview Laptop installment' })
    ).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Next month' }))
    expect(useReadPaymentOccurrencesLedgersPaymentOccurrencesGet).toHaveBeenLastCalledWith(
      { start_date: '2026-11-01', end_date: '2026-11-30', as_of: '2026-10-06' },
      expect.anything()
    )
    expect(screen.getByRole('button', { name: 'Preview Laptop installment' })).toBeInTheDocument()
    expect(screen.queryByText('No payments on this date.')).not.toBeInTheDocument()
  })

  it('marks a November-start installment only in its scheduled months with its account card', () => {
    setInstallments([
      {
        ...INSTALLMENT,
        start_date: '2026-11-06',
        next_due_date: '2026-11-06',
        installments_paid: 0,
      },
    ])
    vi.mocked(useReadPaymentOccurrencesLedgersPaymentOccurrencesGet).mockImplementation(
      (params) => {
        const month = params?.start_date?.slice(0, 7)
        const paymentNumber = month === '2026-11' ? 1 : month === '2026-12' ? 2 : null
        const items = paymentNumber
          ? [
              {
                ...INSTALLMENT_OCCURRENCE,
                occurrence_date: `${month}-06`,
                payment_number: paymentNumber,
                amount: 502.27,
              },
            ]
          : []
        return {
          data: {
            items,
            count: items.length,
            start_date: params?.start_date,
            end_date: params?.end_date,
            as_of: '2026-10-06',
          },
          isLoading: false,
          isError: false,
        } as ReturnType<typeof useReadPaymentOccurrencesLedgersPaymentOccurrencesGet>
      }
    )
    render(<OverviewSidebar baseCurrency="HKD" stacked />)
    expect(screen.getByRole('button', { name: /, 6 Oct, no charges/ })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Next month' }))
    const novemberDay = screen.getByRole('button', { name: /, 6 Nov, 1 charge/ })
    const mark = within(novemberDay).getByTitle('Laptop')
    expect(mark.querySelector('[data-card-thumbnail]')).toHaveAttribute(
      'data-card-art',
      CARD_ARTWORK[0].id
    )
    fireEvent.click(novemberDay)
    expect(screen.getByRole('button', { name: 'Preview Laptop installment' })).toHaveTextContent(
      '1/6'
    )
    fireEvent.click(screen.getByRole('button', { name: 'Next month' }))
    fireEvent.click(screen.getByRole('button', { name: /, 6 Dec, 1 charge/ }))
    expect(screen.getByRole('button', { name: 'Preview Laptop installment' })).toHaveTextContent(
      '2/6'
    )
  })

  it('waits for installment data and reports failures without presenting an empty result', () => {
    setInstallments([], true)
    const { rerender } = render(<OverviewSidebar baseCurrency="HKD" />)
    expect(screen.getByLabelText('Loading upcoming payments')).toBeInTheDocument()
    setInstallments([], false, true)
    rerender(<OverviewSidebar baseCurrency="HKD" />)
    expect(screen.getByRole('alert')).toHaveTextContent('Unable to load billing dates')
    expect(screen.queryByText('No subscriptions or installments.')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Preview Spotify subscription' })).toBeInTheDocument()
  })

  it('distinguishes a failed calendar query from an empty selected date', () => {
    setOccurrences([], true)
    render(<OverviewSidebar baseCurrency="HKD" />)
    fireEvent.click(screen.getByRole('button', { name: /, 6 Oct, no charges/ }))
    expect(screen.getByText('Payment details are unavailable.')).toBeInTheDocument()
    expect(screen.queryByText('No payments on this date.')).not.toBeInTheDocument()
  })
})
