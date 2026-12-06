import type { AccountResponse } from '@/shared/api'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MostUsedCardsCarousel, selectMostUsedCards } from './MostUsedCardsCarousel'

beforeEach(() =>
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
)
afterEach(() => vi.unstubAllGlobals())

function account(
  id: string,
  count: number | null,
  extra: Partial<AccountResponse> = {}
): AccountResponse {
  return {
    id,
    name: id,
    type: 'credit_card',
    card_network: 'visa',
    currency_code: 'HKD',
    current_balance: -12.34,
    include_net_worth: true,
    purchase_count_90d: count,
    last_activity_date: '2026-09-05',
    ...extra,
  }
}

describe('Most used cards carousel', () => {
  it.each(['Open card Visa Gold', 'View card details for Visa Gold'])(
    'opens detail directly from %s',
    (trigger) => {
      render(
        <MemoryRouter initialEntries={['/accounts']}>
          <Routes>
            <Route
              path="/accounts"
              element={
                <MostUsedCardsCarousel accounts={[account('visa-id', 10, { name: 'Visa Gold' })]} />
              }
            />
            <Route path="/accounts/visa-id" element={<p>Account detail page</p>} />
          </Routes>
        </MemoryRouter>
      )
      fireEvent.click(screen.getByRole('button', { name: trigger }))
      expect(screen.getByText('Account detail page')).toBeInTheDocument()
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    }
  )

  it('ranks real purchase counts, includes debit cards and excludes archived/non-card/unknown usage', () => {
    const accounts = [
      account('older', 8, { last_activity_date: '2026-08-01' }),
      account('newer', 8),
      account('debit', 20, { type: 'asset', card_network: 'mastercard' }),
      account('third', 12),
      account('fifth', 5),
      account('sixth', 1),
      account('archived', 100, { archived_at: '2026-09-01T00:00:00Z' }),
      account('cash', 200, { type: 'asset', card_network: 'generic' }),
      account('unknown', null),
      account('system', 100, { is_system: true }),
    ]
    const before = accounts.map((a) => a.id)
    expect(selectMostUsedCards(accounts).map((a) => a.id)).toEqual([
      'debit',
      'third',
      'newer',
      'older',
      'fifth',
    ])
    expect(accounts.map((a) => a.id)).toEqual(before)
    expect(selectMostUsedCards([account('only', 0)])).toHaveLength(1)
  })

  it('renders the shared card face and real money, detail triggers and keyboard/arrow scrolling', () => {
    let deliverInitialSize!: () => void
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: () => void) { deliverInitialSize = callback }
      observe() {}
      disconnect() {}
    })
    const width = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(500)
    const scrollWidth = vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(1500)
    const cardWidth = vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(248)
    try {
      const { unmount } = render(
        <MemoryRouter>
          <MostUsedCardsCarousel
            accounts={[account('Visa Gold', 10, { card_last4: '7486' }), account('Other card', 5)]}
          />
        </MemoryRouter>
      )
      const link = screen.getByRole('button', { name: 'Open card Visa Gold' })
      expect(link).not.toHaveAttribute('aria-haspopup')
      const card = link.closest('li')!
      const face = card.querySelector('[data-card-surface="vestry"]')
      if (!face) throw new Error('Missing card artwork')
      expect(face).toHaveClass('account-card-face--vestry')
      expect(face).toHaveAttribute('data-card-artwork-only', 'true')
      expect(face.textContent).toBe('')
      expect(face).not.toContainElement(link)
      expect(face.querySelector('.account-balance-privacy')).toBeNull()
      expect(face.querySelector('.account-card-art-shade')).toBeNull()
      expect(card.querySelector('[data-card-surface="brand"]')).toBeNull()
      expect(card).toHaveTextContent('7486')
      expect(card).toHaveTextContent('-12.34 HKD')
      fireEvent.click(screen.getByRole('button', { name: 'Hide balance for Visa Gold' }))
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      expect(card.querySelector('[data-money-privacy]')).toHaveAttribute(
        'aria-label',
        'Balance hidden'
      )
      fireEvent.click(screen.getByRole('button', { name: 'Show balance for Visa Gold' }))
      expect(card).toHaveTextContent('-12.34 HKD')
      expect(card).not.toHaveTextContent('purchases')
      expect(card).not.toHaveTextContent('Card holder')
      expect(card).not.toHaveTextContent('Expires')
      expect(link).toHaveClass('vestry-type-normal')
      expect(link).not.toHaveClass('account-card-face-title')
      expect(card.children).toHaveLength(2)
      expect(screen.getAllByRole('listitem')).toHaveLength(2)
      const list = screen.getByRole('list', { name: 'Most used cards' })
      expect(list).toHaveClass('horizontal-scroll-fade-mask', 'scroll-px-1')
      expect(list.style.maskImage).toBe('')
      const scrollBy = vi.fn()
      const scrollTo = vi.fn()
      Object.defineProperty(list, 'scrollBy', { value: scrollBy, configurable: true })
      Object.defineProperty(list, 'scrollTo', { value: scrollTo, configurable: true })
      act(deliverInitialSize)
      expect(screen.getByRole('button', { name: 'Previous cards' })).toBeDisabled()
      fireEvent.click(screen.getByRole('button', { name: 'Next cards' }))
      expect(scrollBy).toHaveBeenLastCalledWith({ left: 264 })
      fireEvent.keyDown(list, { key: 'ArrowLeft' })
      expect(scrollBy).toHaveBeenLastCalledWith({ left: -264 })
      fireEvent.keyDown(list, { key: 'End' })
      expect(scrollTo).toHaveBeenLastCalledWith({ left: 1500 })
      list.scrollLeft = 1000
      fireEvent.scroll(list)
      expect(screen.getByRole('button', { name: 'Next cards' })).toBeDisabled()
      expect(screen.getByRole('button', { name: 'Previous cards' })).toBeEnabled()
      unmount()
    } finally {
      width.mockRestore()
      scrollWidth.mockRestore()
      cardWidth.mockRestore()
    }
  })

  it('does not invent cards when there are none or usage has not loaded', () => {
    const { container, rerender } = render(<MostUsedCardsCarousel accounts={[]} />, {
      wrapper: MemoryRouter,
    })
    expect(container).toBeEmptyDOMElement()
    rerender(<MostUsedCardsCarousel accounts={[account('not loaded', null)]} />)
    expect(container).toBeEmptyDOMElement()
  })
})
