import { AccountFavoriteButton } from '@/components/accounts/AccountFavoriteButton'
import { customFetch } from '@/shared/api/fetcher'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'
import { FavoriteAccounts } from './FavoriteAccounts'

vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'hover-user' } }) }))
vi.mock('@/hooks/usePrefersReducedMotion', () => ({ usePrefersReducedMotion: () => true }))
vi.mock('./navigationPrefetch', () => ({ usePrefetchNavigationData: () => vi.fn() }))
vi.mock('@/shared/api/fetcher', () => ({ customFetch: vi.fn() }))
vi.mock('@/shared/api/generated/endpoints/accounts/accounts', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useListAccountsAccountsGet: () => ({
    data: {
      data: [
        {
          id: 'card-1',
          name: 'Visa Gold',
          type: 'asset',
          currency_code: 'HKD',
          card_network: 'visa',
        },
        {
          id: 'card-2',
          name: 'Cash',
          type: 'asset',
          currency_code: 'HKD',
          card_network: 'generic',
        },
      ],
    },
  }),
}))
const response = {
  transactions: [
    {
      id: 'tx',
      type: 'expense',
      description: 'Coffee',
      date: '2026-10-16',
      amount: 30,
      currency: 'HKD',
      source_account_id: 'card-1',
    },
  ],
  total: 1,
  page: 1,
  limit: 5,
}

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AccountFavoriteButton accountId="card-1" />
        <AccountFavoriteButton accountId="card-2" />
        <FavoriteAccounts userId="hover-user" pathname="/accounts" onNavigate={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>
  )
  fireEvent.click(screen.getAllByRole('button', { name: 'Add account to favorites' })[0])
  fireEvent.click(screen.getByRole('button', { name: 'Add account to favorites' }))
  return { ...view, client }
}
beforeEach(() => {
  window.localStorage.clear()
  vi.mocked(customFetch).mockReset().mockResolvedValue(response)
})

it('does not fetch on a quick pass or touch and requests only five rows after intent', async () => {
  show()
  const link = screen.getByRole('link', { name: 'Visa Gold' })
  fireEvent.pointerEnter(link, { pointerType: 'mouse' })
  fireEvent.pointerLeave(link)
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 230))
  })
  expect(customFetch).not.toHaveBeenCalled()
  fireEvent.pointerEnter(link, { pointerType: 'touch' })
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 230))
  })
  expect(customFetch).not.toHaveBeenCalled()
  fireEvent.pointerEnter(link, { pointerType: 'mouse' })
  expect(customFetch).not.toHaveBeenCalled()
  expect(await screen.findByText('Coffee')).toBeInTheDocument()
  expect(customFetch).toHaveBeenCalledOnce()
  expect(customFetch).toHaveBeenCalledWith(
    '/transactions/list?page=1&limit=5&account_id=card-1',
    expect.objectContaining({ signal: expect.any(AbortSignal) })
  )
  fireEvent.pointerLeave(link)
  fireEvent.pointerEnter(screen.getByRole('tooltip'), { pointerType: 'mouse' })
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 130))
  })
  expect(screen.getByText('Coffee')).toBeInTheDocument()
  fireEvent.pointerLeave(screen.getByRole('tooltip'))
  await waitFor(() => expect(screen.queryByRole('tooltip')).not.toBeInTheDocument())
  fireEvent.pointerEnter(link, { pointerType: 'mouse' })
  await screen.findByText('Coffee')
  expect(customFetch).toHaveBeenCalledOnce()
})

it('aborts an unfinished request on switching accounts and hides stale content', async () => {
  let signal: AbortSignal | undefined
  vi.mocked(customFetch).mockImplementation((_url, options) => {
    signal = options?.signal as AbortSignal
    return new Promise(() => {})
  })
  const view = show()
  fireEvent.pointerEnter(screen.getByRole('link', { name: 'Visa Gold' }), { pointerType: 'mouse' })
  await waitFor(() => expect(customFetch).toHaveBeenCalledOnce())
  const firstSignal = signal!
  fireEvent.pointerEnter(screen.getByRole('link', { name: 'Cash' }), { pointerType: 'mouse' })
  await waitFor(() => expect(firstSignal.aborted).toBe(true))
  expect(screen.queryByText('Coffee')).not.toBeInTheDocument()
  await waitFor(() => expect(customFetch).toHaveBeenCalledTimes(2))
  const secondSignal = signal!
  view.unmount()
  expect(secondSignal.aborted).toBe(true)
  view.client.clear()
})

it('reuses the surface and content instance when switching accounts and returning to cached data', async () => {
  vi.mocked(customFetch).mockImplementation(async (url) => ({
    ...response,
    transactions: [{
      ...response.transactions[0],
      id: String(url).includes('card-2') ? 'cash-tx' : 'tx',
      description: String(url).includes('card-2') ? 'Cash lunch' : 'Coffee',
    }],
  }))
  const view = show()
  const first = screen.getByRole('link', { name: 'Visa Gold' })
  const second = screen.getByRole('link', { name: 'Cash' })
  fireEvent.pointerEnter(first, { pointerType: 'mouse' })
  await screen.findByText('Coffee')
  const popup = screen.getByRole('tooltip')
  const body = popup.querySelector('.codex-session-hover-body')
  fireEvent.pointerLeave(first)
  fireEvent.pointerEnter(second, { pointerType: 'mouse' })
  expect(screen.getByRole('tooltip')).toBe(popup)
  expect(popup).toHaveTextContent('Cash')
  expect(popup).not.toHaveTextContent('Coffee')
  expect(customFetch).toHaveBeenCalledOnce()
  await screen.findByText('Cash lunch')
  expect(screen.getByRole('tooltip')).toBe(popup)
  expect(popup.querySelector('.codex-session-hover-body')).toBe(body)
  expect(screen.queryByText('Coffee')).not.toBeInTheDocument()
  fireEvent.pointerLeave(second)
  fireEvent.pointerEnter(first, { pointerType: 'mouse' })
  await screen.findByText('Coffee')
  expect(screen.getByRole('tooltip')).toBe(popup)
  expect(popup.querySelector('.codex-session-hover-body')).toBe(body)
  expect(customFetch).toHaveBeenCalledTimes(2)
  view.unmount()
  view.client.clear()
})
