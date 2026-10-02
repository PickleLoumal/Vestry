import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AccountsPage } from './index'

const query = vi.hoisted(() => ({
  data: undefined as { data: [] } | undefined,
  isPending: false,
  isError: false,
  isFetching: false,
  refetch: vi.fn(),
}))
vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD', ledger: { id: 'ledger' }, isLoading: false }),
}))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/shared/api', () => ({
  useListAccountsAccountsGet: () => query,
  useCreateAccountAccountsPost: () => ({}),
  useUpdateAccountAccountsAccountIdPut: () => ({}),
  customFetch: vi.fn(),
}))
vi.mock('@/components/transactions/api', () => ({
  QUANT_OVERVIEW_CASH_FLOW_MONTHS: 12,
  useQuantDeepscan: () => ({}),
  useQuantOverviewPeriod: () => ({}),
  useCategoryMatrix: () => ({}),
  invalidateLedgerDerivedQueries: vi.fn(),
}))

function showPage() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <AccountsPage />
      </MemoryRouter>
    </QueryClientProvider>
  )
}
describe('Accounts load failures', () => {
  beforeEach(() => {
    Object.assign(query, { data: undefined, isPending: false, isError: false, isFetching: false })
    query.refetch.mockReset()
  })
  it('shows a retryable error instead of telling users their accounts are empty', () => {
    query.isError = true
    showPage()
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load accounts')
    expect(screen.queryByText('No accounts yet')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(query.refetch).toHaveBeenCalledTimes(1)
  })
  it('does not show the empty state while the account request is pending', () => {
    query.isPending = true
    showPage()
    expect(screen.getByRole('status')).toHaveTextContent('Loading accounts')
    expect(screen.queryByText('No accounts yet')).not.toBeInTheDocument()
  })
  it('shows the empty state after a successful empty response', () => {
    query.data = { data: [] }
    showPage()
    expect(screen.getByText('No accounts yet')).toBeInTheDocument()
  })
})
