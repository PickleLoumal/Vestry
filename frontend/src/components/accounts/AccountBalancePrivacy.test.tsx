import type { AccountResponse } from '@/shared/api'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AccountBalancePrivacy } from './AccountBalancePrivacy'

const account: AccountResponse = {
  id: 'card',
  name: 'Visa Gold',
  type: 'credit_card',
  card_network: 'visa',
  currency_code: 'HKD',
  current_balance: 2854256.78,
  include_net_worth: true,
  credit_card: { available_credit: 99 },
  balance_changes: {
    as_of: '2026-09-05',
    currency: 'HKD',
    today_amount: -0.96,
    today_percent: -0.37,
    all_time_amount: 100,
  },
}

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
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('Account balance source privacy interaction', () => {
  it('does not pin the eye after pointer focus, but preserves keyboard focus visibility', () => {
    vi.useFakeTimers()
    const { container, unmount } = render(<AccountBalancePrivacy account={account} />)
    const region = container.firstElementChild!
    const toggle = screen.getByRole('button')
    fireEvent.mouseEnter(region)
    fireEvent.pointerDown(toggle, { pointerType: 'mouse' })
    act(() => toggle.focus())
    fireEvent.pointerUp(toggle, { pointerType: 'mouse' })
    fireEvent.click(toggle)
    fireEvent.mouseLeave(region)
    expect(toggle).toHaveFocus()
    expect(toggle).toHaveAttribute('data-privacy-toggle-visible', 'false')
    act(() => vi.advanceTimersByTime(240))
    expect(container.querySelector('[data-money-privacy]')).toHaveAttribute(
      'data-money-privacy',
      'private-compact'
    )
    fireEvent.mouseEnter(region)
    expect(toggle).toHaveAttribute('data-privacy-toggle-visible', 'true')
    fireEvent.mouseLeave(region)
    expect(toggle).toHaveAttribute('data-privacy-toggle-visible', 'false')
    fireEvent.keyDown(toggle, { key: 'Enter' })
    expect(toggle).toHaveAttribute('data-privacy-toggle-visible', 'true')
    act(() => toggle.blur())
    expect(toggle).toHaveAttribute('data-privacy-toggle-visible', 'false')
    unmount()
  })
  it('keeps MoneyParts without a change row, hides on click, then compacts after leaving', () => {
    vi.useFakeTimers()
    const { container, unmount } = render(<AccountBalancePrivacy account={account} />)
    const region = container.firstElementChild!
    const amount = container.querySelector('[data-money-privacy]')!
    expect(amount).toHaveAttribute('aria-label', '2,854,256.78 HKD')
    expect(amount.querySelector('[class*="0.78em"]')).not.toBeNull()
    expect(container.querySelector('[data-balance-change]')).toBeNull()
    const toggle = screen.getByRole('button', { name: 'Hide balance for Visa Gold' })
    expect(toggle).toHaveAttribute('data-privacy-toggle-visible', 'false')
    fireEvent.mouseEnter(region)
    expect(toggle).toHaveAttribute('data-privacy-toggle-visible', 'true')
    fireEvent.click(toggle)
    expect(amount).toHaveAttribute('aria-label', 'Balance hidden')
    expect(amount).toHaveAttribute('data-money-privacy', 'private-wide')
    act(() => vi.advanceTimersByTime(1000))
    expect(amount).toHaveAttribute('data-money-privacy', 'private-wide')
    fireEvent.mouseLeave(region)
    act(() => vi.advanceTimersByTime(239))
    expect(amount).toHaveAttribute('data-money-privacy', 'private-wide')
    act(() => vi.advanceTimersByTime(1))
    expect(amount).toHaveAttribute('data-money-privacy', 'private-compact')
    // JSDOM does not track the browser's keyboard focus-visible modality.
    const focusVisible = vi.spyOn(toggle, 'matches').mockReturnValue(true)
    act(() => toggle.focus())
    expect(toggle).toHaveAttribute('data-privacy-toggle-visible', 'true')
    fireEvent.click(toggle)
    expect(amount).toHaveAttribute('data-money-privacy', 'public')
    expect(amount).toHaveAttribute('aria-label', '2,854,256.78 HKD')
    focusVisible.mockRestore()
    unmount()
  })

  it('cancels pending compaction on fast reveal and omits changes for every data state', () => {
    vi.useFakeTimers()
    const { container, rerender, unmount } = render(
      <AccountBalancePrivacy account={{ ...account, balance_changes: undefined }} />
    )
    expect(screen.queryByText('Today’s change unavailable')).not.toBeInTheDocument()
    const toggle = screen.getByRole('button')
    fireEvent.click(toggle)
    act(() => vi.advanceTimersByTime(100))
    fireEvent.click(toggle)
    act(() => vi.advanceTimersByTime(500))
    expect(container.querySelector('[data-money-privacy]')).toHaveAttribute(
      'data-money-privacy',
      'public'
    )
    rerender(
      <AccountBalancePrivacy
        account={{
          ...account,
          balance_changes: { ...account.balance_changes!, today_amount: 0, today_percent: null },
        }}
      />
    )
    expect(container.querySelector('[data-balance-change]')).toBeNull()
    unmount()
  })
})
