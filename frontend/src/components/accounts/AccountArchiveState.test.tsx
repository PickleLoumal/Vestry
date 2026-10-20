import type { AccountResponse } from '@/shared/api'
import {
  getGetAccountAccountsAccountIdGetQueryKey,
  getListAccountsAccountsGetQueryKey,
  useGetAccountAccountsAccountIdGet,
} from '@/shared/api/generated/endpoints/accounts/accounts'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { AccountArchiveStateProvider, accountArchiveStateKey } from './AccountArchiveState'
import { AccountCardFace } from './AccountCardFace'
import { AccountCardThumbnail } from './AccountCardThumbnail'
import { useAccountArchiveMutation } from './useAccountArchiveMutation'

const fetchMock = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetchMock }))
vi.mock('@/components/transactions/api', () => ({
  invalidateLedgerDerivedQueries: vi.fn(),
}))
const account: AccountResponse = {
  id: 'card',
  name: 'Visa Gold',
  type: 'credit_card',
  currency_code: 'HKD',
  current_balance: -100,
  include_net_worth: true,
  archived_at: null,
}
const archived = { ...account, archived_at: '2026-10-17T00:00:00Z' }
const archiveKey = getListAccountsAccountsGetQueryKey({ archived: true })

function Cards() {
  const mutation = useAccountArchiveMutation()
  const { data: detail } = useGetAccountAccountsAccountIdGet('card')
  return (
    <>
      <span data-testid="detail">{detail?.name}</span>
      {/* Historical mentions/transactions carry identity only. */}
      <AccountCardThumbnail account={{ id: 'card', name: 'Visa Gold' }} />
      <AccountCardThumbnail account={{ id: 'card', name: 'Visa Gold' }} />
      <AccountCardFace account={archived} surface="vestry" artworkOnly />
      <button type="button" onClick={() => mutation.mutate({ id: 'card', archived: true })}>
        Freeze
      </button>
      <button type="button" onClick={() => mutation.mutate({ id: 'card', archived: false })}>
        Restore
      </button>
    </>
  )
}
function setup(initial: AccountResponse[] | undefined) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: Number.POSITIVE_INFINITY },
      mutations: { retry: false },
    },
  })
  // An empty active list must have no effect on detail access.
  client.setQueryData(getListAccountsAccountsGetQueryKey(), {
    data: [],
    count: 0,
  })
  client.setQueryData(getGetAccountAccountsAccountIdGetQueryKey('card'), archived)
  if (initial) {
    client.setQueryData(archiveKey, { data: initial, count: initial.length })
    client.setQueryData(accountArchiveStateKey, {
      archived_account_ids: initial.map((account) => account.id),
    })
  }
  const view = render(
    <QueryClientProvider client={client}>
      <AccountArchiveStateProvider>
        <Cards />
      </AccountArchiveStateProvider>
    </QueryClientProvider>
  )
  return { ...view, client }
}
beforeEach(() => fetchMock.mockReset())

it('loads archive state once for identity-only cards and preserves readable detail', async () => {
  fetchMock.mockResolvedValue({ archived_account_ids: [archived.id] })
  const { container } = setup(undefined)
  await waitFor(() =>
    expect(container.querySelectorAll('[data-card-frozen="true"]')).toHaveLength(3)
  )
  expect(fetchMock).toHaveBeenCalledTimes(1)
  expect(fetchMock.mock.calls[0][0]).toBe('/accounts/archive-state')
  expect(screen.getByTestId('detail')).toHaveTextContent('Visa Gold')
})

it('shares pending frost, rollback, archive and restore across full and miniature cards', async () => {
  const { container, client } = setup([])
  const expectFrost = async (value: boolean) =>
    waitFor(() =>
      expect(container.querySelectorAll(`[data-card-frozen="${value}"]`)).toHaveLength(3)
    )
  await expectFrost(false)
  let reject!: (error: Error) => void
  fetchMock.mockReturnValueOnce(
    new Promise((_, fail) => {
      reject = fail
    })
  )
  fireEvent.click(screen.getByText('Freeze'))
  await expectFrost(true)
  await act(async () => reject(new Error('Offline')))
  await expectFrost(false)

  fetchMock.mockResolvedValueOnce({ account: archived })
  fireEvent.click(screen.getByText('Freeze'))
  await waitFor(() =>
    expect(client.getQueryData(getGetAccountAccountsAccountIdGetQueryKey('card'))).toEqual(archived)
  )
  await expectFrost(true)
  expect(screen.getByTestId('detail')).toHaveTextContent('Visa Gold')

  fetchMock.mockResolvedValueOnce({ account })
  fireEvent.click(screen.getByText('Restore'))
  await expectFrost(false)
  await waitFor(() =>
    expect(client.getQueryData(getGetAccountAccountsAccountIdGetQueryKey('card'))).toEqual(account)
  )
  expect(client.getQueryData(archiveKey)).toEqual({ data: [], count: 0 })
  expect(client.getQueryData(accountArchiveStateKey)).toEqual({ archived_account_ids: [] })
})
