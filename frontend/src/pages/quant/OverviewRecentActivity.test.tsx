import { useTransactionsList } from '@/components/transactions/api'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OverviewRecentActivity } from './OverviewRecentActivity'

vi.mock('@/components/transactions/api', () => ({
  useTransactionsList: vi.fn(),
}))

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', () => ({
  useListAccountsAccountsGet: vi.fn(),
}))

const useTransactionsListMock = vi.mocked(useTransactionsList)
const useListAccountsMock = vi.mocked(useListAccountsAccountsGet)

describe('OverviewRecentActivity', () => {
  beforeEach(() => {
    useListAccountsMock.mockReturnValue({ data: { data: [] } } as ReturnType<
      typeof useListAccountsAccountsGet
    >)
    useTransactionsListMock.mockReturnValue({
      data: { transactions: [], total: 0, page: 1, limit: 12 },
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useTransactionsList>)
  })

  it('follows the page-level period bounds when they change', () => {
    const rendered = render(
      <MemoryRouter>
        <OverviewRecentActivity startDate="2026-07-01" endDate="2026-07-22" />
      </MemoryRouter>
    )

    expect(useTransactionsListMock).toHaveBeenLastCalledWith({
      page: 1,
      limit: 12,
      startDate: '2026-07-01',
      endDate: '2026-07-22',
    })

    rendered.rerender(
      <MemoryRouter>
        <OverviewRecentActivity startDate="2026-04-22" endDate="2026-07-22" />
      </MemoryRouter>
    )

    expect(useTransactionsListMock).toHaveBeenLastCalledWith({
      page: 1,
      limit: 12,
      startDate: '2026-04-22',
      endDate: '2026-07-22',
    })
    const heading = screen.getByRole('heading', { name: 'Recent activity' })
    expect(heading).toHaveClass('text-xs', 'font-normal', 'text-muted-foreground')
    expect(heading.closest('header')).toHaveClass('h-6', 'items-start', 'px-3', 'pt-2.5')
    expect(screen.getByRole('link', { name: 'View transactions' })).toHaveClass(
      'h-6',
      'text-[11px]'
    )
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
        <OverviewRecentActivity startDate="2026-07-01" endDate="2026-07-22" />
      </MemoryRouter>
    )

    expect(
      screen.getByRole('table', { name: 'Transaction activity' }).parentElement?.parentElement
    ).toHaveClass('px-3', 'pt-2')
  })
})
