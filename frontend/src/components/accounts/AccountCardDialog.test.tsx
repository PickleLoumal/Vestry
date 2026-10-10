import type { AccountResponse } from '@/shared/api'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MostUsedCardsCarousel } from './MostUsedCardsCarousel'

const fetchMock = vi.hoisted(() => vi.fn())
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/hooks/useLocalDateKey', () => ({ useLocalDateKey: () => '2026-09-05' }))
vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetchMock }))

function AccountCardDialog({ account }: { account: AccountResponse }) {
  return (
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}
    >
      <MostUsedCardsCarousel accounts={[{ ...account, purchase_count_90d: 1 }]} />
    </QueryClientProvider>
  )
}

vi.mock('@/components/transactions/api', () => ({
  useTransactionsList: () => ({ data: { transactions: [] }, isPending: false, isError: false }),
  invalidateLedgerDerivedQueries: vi.fn(),
}))

const account: AccountResponse = {
  id: 'visa-id',
  name: 'Visa Gold',
  type: 'credit_card',
  card_network: 'visa',
  card_last4: '7486',
  currency_code: 'HKD',
  current_balance: -17914.84,
  include_net_worth: true,
  last_activity_date: '2026-09-02',
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      disconnect() {}
    }
  )
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
    }))
  )
})
afterEach(() => vi.unstubAllGlobals())

describe('Account card drawer', () => {
  it('archives and restores through the real endpoint contract, survives roster removal, and keeps state on failure', async () => {
    const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
    const content = (accounts: AccountResponse[]) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <MostUsedCardsCarousel accounts={accounts} />
        </MemoryRouter>
      </QueryClientProvider>
    )
    const { rerender } = render(content([{ ...account, purchase_count_90d: 1 }]))
    fireEvent.click(screen.getByRole('button', { name: 'Open card Visa Gold' }))
    fireEvent.click(screen.getByRole('button', { name: 'Show back of Visa Gold' }))
    const toggle = screen.getByRole('switch', { name: 'Archive account' })
    expect(within(screen.getByRole('dialog')).getByText('3 days ago')).toHaveAttribute(
      'title',
      '2026-09-02'
    )
    let rejectArchive!: (error: Error) => void
    fetchMock.mockReturnValueOnce(
      new Promise((_, reject) => {
        rejectArchive = reject
      })
    )
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    expect(toggle).toBeDisabled()
    expect(screen.getByRole('dialog').querySelectorAll('[data-card-frozen="true"]')).toHaveLength(2)
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1))
    await act(async () => rejectArchive(new Error('Account has active dependencies')))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('active dependencies'))
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    expect(screen.getByRole('dialog').querySelectorAll('[data-card-frozen="false"]')).toHaveLength(
      2
    )
    fetchMock.mockResolvedValueOnce({
      success: true,
      account: { ...account, archived_at: '2026-09-05T00:00:00Z' },
    })
    fireEvent.click(toggle)
    await waitFor(() => expect(toggle).toBeEnabled())
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    expect(fetchMock).toHaveBeenLastCalledWith('/accounts/visa-id/archive', { method: 'POST' })
    rerender(content([]))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByRole('dialog').querySelectorAll('[data-card-frozen="true"]')).toHaveLength(2)
    const frostImages = screen.getByRole('dialog').querySelectorAll('img[data-card-frozen="true"]')
    expect(frostImages[0]).toHaveAttribute('src', expect.stringContaining('vestry-card-frost.png'))
    expect(frostImages[1]).toHaveAttribute('src', expect.stringContaining('vestry-card-frost.png'))
    fetchMock.mockResolvedValueOnce({ success: true, account: { ...account, archived_at: null } })
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    expect(screen.getByRole('dialog').querySelectorAll('[data-card-frozen="false"]')).toHaveLength(
      2
    )
    await waitFor(() => expect(toggle).toBeEnabled())
    expect(fetchMock).toHaveBeenLastCalledWith('/accounts/visa-id/restore', { method: 'POST' })
  })
  it('opens the account detail route from the action below the card panel', async () => {
    render(
      <MemoryRouter initialEntries={['/accounts']}>
        <Routes>
          <Route path="/accounts" element={<AccountCardDialog account={account} />} />
          <Route path="/accounts/:id" element={<h1>Account detail page</h1>} />
        </Routes>
      </MemoryRouter>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Open card Visa Gold' }))
    const action = screen.getByRole('button', { name: 'View detail' })
    expect(action.closest('.account-card-dialog-panel')).toBeNull()
    expect(action.closest('[role="dialog"]')).not.toBeNull()
    fireEvent.click(action)
    expect(await screen.findByRole('heading', { name: 'Account detail page' })).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('opens from the face, flips and expands real saved details, closes with Escape and restores focus', async () => {
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <AccountCardDialog account={account} />
      </MemoryRouter>
    )
    const trigger = screen.getByRole('button', { name: 'View card details for Visa Gold' })
    const faceWrapper = trigger.closest('li')?.firstElementChild
    if (!(faceWrapper instanceof HTMLElement)) throw new Error('Missing card face wrapper')
    vi.spyOn(faceWrapper, 'getBoundingClientRect').mockReturnValue({ width: 400 } as DOMRect)
    fireEvent.click(trigger)
    const dialog = screen.getByRole('dialog', { name: 'Visa Gold card details' })
    expect(dialog.style.width).toContain('450px')
    const information = within(dialog).getByRole('region', { name: 'Account information' })
    const balance = within(information).getByLabelText('-17,914.84 HKD')
    expect(balance).toHaveClass('proportional-nums')
    expect(balance).not.toHaveClass('tabular-nums')
    expect(information).toHaveClass('account-card-information')
    const back = dialog.querySelector('[data-card-side="back"]')
    expect(back).toHaveClass('account-card-face--vestry')
    expect(back?.querySelector('.account-card-back-stripe')).not.toBeNull()
    expect(back).toHaveAttribute('data-card-artwork-only', 'true')
    expect(back?.textContent).toBe('')
    expect(dialog.querySelectorAll('.account-card-drawer-reflection')).toHaveLength(2)
    expect(back).not.toHaveTextContent('Visa Gold')
    expect(back?.querySelector('[data-card-network]')).toBeNull()
    expect(dialog.querySelector('.account-card-drawer-front')).toBeNull()
    expect(within(information).queryByText('Account')).not.toBeInTheDocument()
    expect(within(dialog).queryByRole('region', { name: 'Wire details' })).not.toBeInTheDocument()
    expect(within(dialog).queryByRole('region', { name: 'Direct deposit' })).not.toBeInTheDocument()
    expect(within(dialog).getByRole('region', { name: 'Recent transactions' })).toBeInTheDocument()
    expect(dialog).toHaveTextContent('-17,914.84 HKD')
    const flip = within(dialog).getByRole('button', { name: 'Show back of Visa Gold' })
    expect(flip).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(flip)
    await waitFor(() => {
      const layers = dialog.querySelectorAll<HTMLElement>(
        '.account-card-drawer-flip, .account-card-drawer-3d'
      )
      for (const layer of layers) expect(layer.style.willChange).toBe('auto')
    })
    expect(within(dialog).getByRole('button', { name: 'Show front of Visa Gold' })).toHaveAttribute(
      'aria-expanded',
      'true'
    )
    expect(within(dialog).getByRole('switch', { name: 'Archive account' })).toBeEnabled()
    for (const demoValue of [
      'Emily Munro',
      '5599 1234 5678 9112',
      '200191847365',
      'TRWICAW1XXX',
      '10/29',
    ]) {
      expect(dialog).not.toHaveTextContent(demoValue)
    }
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(trigger).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Show back of Visa Gold' })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
    await user.click(screen.getByRole('button', { name: 'Close card details' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('copies only real last4, reports clipboard failure and never claims a full number is available', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    render(
      <MemoryRouter>
        <AccountCardDialog account={account} />
      </MemoryRouter>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Open card Visa Gold' }))
    fireEvent.click(screen.getByRole('button', { name: 'Show back of Visa Gold' }))
    const copy = screen.getByRole('button', { name: 'Copy last four digits' })
    fireEvent.click(copy)
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Copied'))
    expect(writeText).toHaveBeenCalledWith('7486')
    writeText.mockRejectedValueOnce(new Error('Denied'))
    fireEvent.click(copy)
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Unable to copy'))
  })

  it('binds each drawer to its account and supports missing card fields without invented values', () => {
    render(
      <MemoryRouter>
        <AccountCardDialog account={account} />
        <AccountCardDialog
          account={{
            ...account,
            id: 'other',
            name: 'Other card',
            card_network: 'generic',
            card_last4: null,
            current_balance: 0,
            last_activity_date: null,
          }}
        />
      </MemoryRouter>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Open card Other card' }))
    const dialog = screen.getByRole('dialog', { name: 'Other card card details' })
    expect(dialog).toHaveTextContent('0.00 HKD')
    expect(dialog).toHaveTextContent('No activity')
    expect(dialog).not.toHaveTextContent('7486')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Show back of Other card' }))
    expect(
      within(dialog).queryByRole('button', { name: 'Copy last four digits' })
    ).not.toBeInTheDocument()
    expect(dialog).not.toHaveTextContent('•••• •••• •••• ••••')
    expect(dialog.querySelectorAll('[data-card-artwork-only="true"]')).toHaveLength(2)
    expect(within(dialog).getByRole('button', { name: 'Show front of Other card' })).toHaveAttribute(
      'aria-expanded',
      'true'
    )
  })
})
