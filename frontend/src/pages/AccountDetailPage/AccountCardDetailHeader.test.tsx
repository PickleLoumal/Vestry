import type { AccountResponse } from '@/shared/api'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AccountArchiveStateProvider } from '@/components/accounts/AccountArchiveState'
import { getListAccountsAccountsGetQueryKey } from '@/shared/api/generated/endpoints/accounts/accounts'
import { AccountCardDetailHeader } from './AccountCardDetailHeader'

const fetchMock = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetchMock }))
vi.mock('@/components/accounts/AccountFavoriteButton', () => ({
  AccountFavoriteButton: () => null,
}))
vi.mock('@/components/transactions/api', () => ({ invalidateLedgerDerivedQueries: vi.fn() }))

const account: AccountResponse = {
  id: 'header-card',
  name: 'Visa Gold',
  type: 'credit_card',
  card_network: 'visa',
  card_last4: '7486',
  currency_code: 'HKD',
  current_balance: -100,
  include_net_worth: true,
  credit_card: {
    credit_limit: 10000,
    available_credit: 9900,
    utilization_pct: 1,
    current_statement_date: '2026-10-14',
    current_payment_due_date: '2026-11-08',
  },
}

function renderHeader(value = account) {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}
    >
      <MemoryRouter>
        <AccountCardDetailHeader account={value} />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

beforeEach(() => fetchMock.mockReset())

describe('Account header card details', () => {
  it('reveals card design, archiving and all editable information only after flipping', () => {
    const { container } = renderHeader()
    expect(screen.queryByRole('region', { name: 'Card information' })).not.toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Vestry card faces' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Change card face' })).not.toBeInTheDocument()
    expect(screen.queryByRole('switch', { name: 'Archive account' })).not.toBeInTheDocument()
    expect(container.querySelector('[inert][aria-hidden="true"]')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Show back of Visa Gold' }))
    expect(screen.getByRole('region', { name: 'Card information' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Vestry card faces' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Change card face' })).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Archive account' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit statement date' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Show front of Visa Gold' }))
    expect(screen.queryByRole('region', { name: 'Card information' })).not.toBeInTheDocument()
    expect(screen.queryByRole('switch', { name: 'Archive account' })).not.toBeInTheDocument()
  })

  it('shares optimistic frost, rollback and restore behavior with the card dialog', async () => {
    const { container } = renderHeader()
    fireEvent.click(screen.getByRole('button', { name: 'Show back of Visa Gold' }))
    const toggle = screen.getByRole('switch', { name: 'Archive account' })
    let reject!: (error: Error) => void
    fetchMock.mockReturnValueOnce(
      new Promise((_, fail) => {
        reject = fail
      })
    )
    fireEvent.click(toggle)
    expect(container.querySelectorAll('[data-card-side] [data-card-frozen="true"]')).toHaveLength(2)
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith('/accounts/header-card/archive', { method: 'POST' })
    )
    await act(async () => reject(new Error('Archive failed')))
    expect(await screen.findByRole('alert')).toHaveTextContent('Archive failed')
    expect(container.querySelectorAll('[data-card-side] [data-card-frozen="false"]')).toHaveLength(
      2
    )
    fetchMock.mockResolvedValueOnce({
      account: { ...account, archived_at: '2026-10-17T00:00:00Z' },
    })
    fireEvent.click(toggle)
    await waitFor(() => expect(toggle).toBeEnabled())
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    expect(container.querySelectorAll('[data-card-side] [data-card-frozen="true"]')).toHaveLength(2)
    fetchMock.mockResolvedValueOnce({ account: { ...account, archived_at: null } })
    fireEvent.click(toggle)
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith('/accounts/header-card/restore', { method: 'POST' })
    )
    await waitFor(() => expect(toggle).toBeEnabled())
    expect(container.querySelectorAll('[data-card-side] [data-card-frozen="false"]')).toHaveLength(
      2
    )
  })
})

it('keeps confirmed archive state when the summary list does not contain the account', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } } })
  const key = getListAccountsAccountsGetQueryKey({ archived: true })
  client.setQueryData(key, { data: [], count: 0 })
  const { container } = render(<QueryClientProvider client={client}><MemoryRouter><AccountArchiveStateProvider><AccountCardDetailHeader account={account}/></AccountArchiveStateProvider></MemoryRouter></QueryClientProvider>)
  fireEvent.click(screen.getByRole('button', { name: 'Show back of Visa Gold' }))
  fetchMock.mockResolvedValueOnce({ account: { ...account, archived_at: '2026-10-17T00:00:00Z' } })
  const toggle = screen.getByRole('switch', { name: 'Archive account' })
  fireEvent.click(toggle)
  await waitFor(() => expect(toggle).toBeEnabled())
  act(() => client.setQueryData(key, { data: [], count: 0 }))
  await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'true'))
  expect(container.querySelectorAll('[data-card-side] [data-card-frozen="true"]')).toHaveLength(2)
  fetchMock.mockResolvedValueOnce({ account: { ...account, archived_at: null } })
  fireEvent.click(toggle)
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/accounts/header-card/restore', { method: 'POST' }))
  await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'false'))
})
