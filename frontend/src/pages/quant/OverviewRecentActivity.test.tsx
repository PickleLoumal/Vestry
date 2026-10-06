import { useTransactionsList } from '@/components/transactions/api'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OverviewRecentActivity } from './OverviewRecentActivity'

vi.mock('@/components/transactions/api', () => ({
  useTransactionsList: vi.fn(),
  useDeleteTransaction: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))

vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({ data: { items: [] } }),
}))

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', () => ({
  useListAccountsAccountsGet: vi.fn(),
}))

vi.mock('@/components/transactions/TransactionEditorDialog', () => ({
  // biome-ignore lint/style/useNamingConvention: mock key matches the component export.
  TransactionEditorDialog: ({
    open,
    transaction,
  }: {
    open: boolean
    transaction?: { description?: string } | null
  }) =>
    open ? (
      <div role="dialog" aria-label={`Edit ${transaction?.description ?? 'transaction'}`} />
    ) : null,
}))

const useTransactionsListMock = vi.mocked(useTransactionsList)
const useAccountsMock = vi.mocked(useListAccountsAccountsGet)

describe('OverviewRecentActivity', () => {
  beforeEach(() => {
    useAccountsMock.mockReturnValue({ data: { data: [] } } as ReturnType<typeof useListAccountsAccountsGet>)
    useTransactionsListMock.mockReturnValue({
      data: { transactions: [], total: 0, page: 1, limit: 10 },
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useTransactionsList>)
  })

  it('follows the page-level period bounds when they change', () => {
    const rendered = render(
      <MemoryRouter>
        <OverviewRecentActivity
          startDate="2026-07-01"
          endDate="2026-07-22"
          timezone="Asia/Hong_Kong"
        />
      </MemoryRouter>
    )

    expect(useTransactionsListMock).toHaveBeenLastCalledWith({
      page: 1,
      limit: 10,
      startDate: '2026-07-01',
      endDate: '2026-07-22',
    })

    rendered.rerender(
      <MemoryRouter>
        <OverviewRecentActivity
          startDate="2026-04-22"
          endDate="2026-07-22"
          timezone="Asia/Hong_Kong"
        />
      </MemoryRouter>
    )

    expect(useTransactionsListMock).toHaveBeenLastCalledWith({
      page: 1,
      limit: 10,
      startDate: '2026-04-22',
      endDate: '2026-07-22',
    })
    expect(screen.getByRole('heading', { name: 'Recent transactions' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'View transactions' })).not.toBeInTheDocument()
    expect(screen.getByText('No recent activity.')).toBeInTheDocument()
  })

  it('uses the same horizontal content insets as the trend card', () => {
    useTransactionsListMock.mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
    } as ReturnType<typeof useTransactionsList>)

    render(
      <MemoryRouter>
        <OverviewRecentActivity
          startDate="2026-07-01"
          endDate="2026-07-22"
          timezone="Asia/Hong_Kong"
        />
      </MemoryRouter>
    )

    const loading = screen.getByLabelText('Loading recent activity')
    expect(loading.closest('.p-4')).toBeTruthy()
  })

  it('can still render without an outer card shell when explicitly embedded', () => {
    render(
      <MemoryRouter>
        <OverviewRecentActivity
          embedded
          startDate="2026-07-01"
          endDate="2026-07-22"
          timezone="Asia/Hong_Kong"
        />
      </MemoryRouter>
    )

    const region = screen.getByLabelText('Recent activity')
    expect(region).not.toHaveClass('border-t')
    expect(region.querySelector('[class*="shadow"]')).toBeNull()
    expect(screen.getByText('No recent activity.')).toBeInTheDocument()
  })

  it('groups recent transactions into the shared statement timeline', () => {
    useAccountsMock.mockReturnValue({
      data: {
        data: [
          {
            id: 'visa-testing',
            name: 'Visa',
            // biome-ignore lint/style/useNamingConvention: mirrors account API wire shape.
            card_last4: '5588',
          },
          {
            id: 'hsbc-card',
            name: 'Visa',
            // biome-ignore lint/style/useNamingConvention: mirrors account API wire shape.
            card_last4: '7894',
          },
        ],
      },
    } as ReturnType<typeof useListAccountsAccountsGet>)
    useTransactionsListMock.mockReturnValue({
      data: {
        transactions: [
          {
            id: 'uber-home',
            type: 'expense',
            amount: 362.58,
            currency: 'HKD',
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            amount_base: 362.58,
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            reporting_currency: 'HKD',
            description: 'Uber 机场回家',
            date: '2026-08-13',
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            source_account_id: 'visa-testing',
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            source_account: 'Visa',
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            destination_account: '',
          },
          {
            id: 'icloud',
            type: 'expense',
            amount: 78.98,
            currency: 'HKD',
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            amount_base: 78.98,
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            reporting_currency: 'HKD',
            description: 'iCloud+',
            date: '2026-08-12',
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            source_account_id: 'hsbc-card',
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            source_account: 'Visa',
            // biome-ignore lint/style/useNamingConvention: mirrors transaction API wire shape.
            destination_account: '',
          },
        ],
        total: 2,
        page: 1,
        limit: 10,
      },
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useTransactionsList>)

    render(
      <MemoryRouter>
        <OverviewRecentActivity
          startDate="2026-08-01"
          endDate="2026-08-13"
          timezone="Asia/Hong_Kong"
        />
      </MemoryRouter>
    )

    expect(screen.getByLabelText('Recent transaction timeline')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'August 13' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'August 12' })).toBeInTheDocument()
    expect(screen.getByText('Uber 机场回家')).toBeInTheDocument()
    expect(screen.getByText('iCloud+')).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()

    const firstDay = screen.getByRole('heading', { name: 'August 13' }).closest('section')
    expect(firstDay).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'August 13' }).parentElement).toHaveTextContent(
      /^August 13\s*Thursday$/
    )
    expect(firstDay?.querySelector('.divide-y')).toBeNull()
    expect(screen.getAllByLabelText('−362.58 HKD')).toHaveLength(1)
    expect(firstDay).toHaveTextContent('•••• 5588')
    expect(firstDay).not.toHaveTextContent('•••• 7894')
    expect(screen.getByRole('heading', { name: 'August 12' }).closest('section'))
      .toHaveTextContent('•••• 7894')

    fireEvent.click(screen.getByRole('button', { name: /Uber 机场回家/ }))
    expect(screen.getByRole('dialog', { name: 'Edit Uber 机场回家' })).toBeInTheDocument()
  })
})
