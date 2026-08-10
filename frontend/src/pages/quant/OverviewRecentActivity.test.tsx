import { useTransactionsList } from '@/components/transactions/api'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OverviewRecentActivity } from './OverviewRecentActivity'

vi.mock('@/components/transactions/api', () => ({
  useTransactionsList: vi.fn(),
}))

const useTransactionsListMock = vi.mocked(useTransactionsList)

describe('OverviewRecentActivity', () => {
  beforeEach(() => {
    useTransactionsListMock.mockReturnValue({
      data: { transactions: [], total: 0, page: 1, limit: 5 },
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
      limit: 5,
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
      limit: 5,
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
        <OverviewRecentActivity startDate="2026-07-01" endDate="2026-07-22" />
      </MemoryRouter>
    )

    const table = screen.getByRole('table', { name: 'Transaction activity' })
    expect(table.closest('.p-4')).toBeTruthy()
  })

  it('can still render without an outer card shell when explicitly embedded', () => {
    render(
      <MemoryRouter>
        <OverviewRecentActivity embedded startDate="2026-07-01" endDate="2026-07-22" />
      </MemoryRouter>
    )

    const region = screen.getByLabelText('Recent activity')
    expect(region).not.toHaveClass('border-t')
    expect(region.querySelector('[class*="shadow"]')).toBeNull()
    expect(screen.getByText('No recent activity.')).toBeInTheDocument()
  })
})
