import { AccountFavoriteButton } from '@/components/accounts/AccountFavoriteButton'
import type { AccountResponse } from '@/shared/api'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'
import { FavoriteAccounts } from './FavoriteAccounts'

let actor = 'favorite-user'
let accounts: AccountResponse[] = []
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: actor } }) }))
vi.mock('@/hooks/usePrefersReducedMotion', () => ({ usePrefersReducedMotion: () => true }))
vi.mock('./navigationPrefetch', () => ({ usePrefetchNavigationData: () => vi.fn() }))
vi.mock('@/shared/api/generated/endpoints/accounts/accounts', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useListAccountsAccountsGet: () => ({ data: { data: accounts } }),
}))

const navigate = vi.fn()
function Harness() {
  return (
    <MemoryRouter>
      <AccountFavoriteButton accountId="card-1" />
      <FavoriteAccounts userId={actor} pathname="/accounts/card-1" onNavigate={navigate} />
    </MemoryRouter>
  )
}

beforeEach(() => {
  window.localStorage.clear()
  actor = 'favorite-user'
  navigate.mockClear()
  accounts = [
    {
      id: 'card-1',
      name: 'Visa Gold',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: 0,
      include_net_worth: true,
      card_network: 'visa',
    },
  ]
})

it('toggles the header star and sidebar together and restores favorites after remount', async () => {
  const view = render(<Harness />)
  expect(screen.queryByRole('link', { name: 'Visa Gold' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Add account to favorites' }))
  expect(screen.getByRole('button', { name: 'Remove account from favorites' })).toHaveAttribute(
    'aria-pressed',
    'true'
  )
  const link = screen.getByRole('link', { name: 'Visa Gold' })
  expect(link).toHaveAttribute('href', '/accounts/card-1')
  expect(link).toHaveAttribute('aria-current', 'page')
  fireEvent.click(link)
  expect(navigate).toHaveBeenCalledOnce()
  view.unmount()
  render(<Harness />)
  expect(screen.getByRole('link', { name: 'Visa Gold' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Remove account from favorites' }))
  await waitFor(() =>
    expect(screen.queryByRole('link', { name: 'Visa Gold' })).not.toBeInTheDocument()
  )
  expect(screen.getByRole('button', { name: 'Add account to favorites' })).toHaveAttribute(
    'aria-pressed',
    'false'
  )
})

it('uses current account names and omits archived or deleted accounts', async () => {
  const view = render(<Harness />)
  fireEvent.click(screen.getByRole('button', { name: 'Add account to favorites' }))
  accounts = [{ ...accounts[0], name: 'Travel card' }]
  view.rerender(<Harness />)
  expect(screen.getByRole('link', { name: 'Travel card' })).toBeInTheDocument()
  accounts = [{ ...accounts[0], archived_at: '2026-10-16T00:00:00Z' }]
  view.rerender(<Harness />)
  await waitFor(() =>
    expect(screen.queryByRole('link', { name: 'Travel card' })).not.toBeInTheDocument()
  )
  accounts = []
  view.rerender(<Harness />)
  expect(screen.queryByText('Favorites')).not.toBeInTheDocument()
})

it('isolates favorites per actor and preserves collapsed state', async () => {
  const view = render(<Harness />)
  fireEvent.click(screen.getByRole('button', { name: 'Add account to favorites' }))
  fireEvent.click(screen.getByRole('button', { name: 'Favorites' }))
  expect(screen.getByRole('button', { name: 'Favorites' })).toHaveAttribute(
    'aria-expanded',
    'false'
  )
  actor = 'other-user'
  view.rerender(<Harness />)
  expect(screen.getByRole('button', { name: 'Add account to favorites' })).toHaveAttribute(
    'aria-pressed',
    'false'
  )
  await waitFor(() => expect(screen.queryByText('Favorites')).not.toBeInTheDocument())
  actor = 'favorite-user'
  view.rerender(<Harness />)
  expect(screen.getByRole('button', { name: 'Remove account from favorites' })).toHaveAttribute(
    'aria-pressed',
    'true'
  )
  expect(screen.getByRole('button', { name: 'Favorites' })).toHaveAttribute(
    'aria-expanded',
    'false'
  )
})
