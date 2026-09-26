import type { AccountResponse } from '@/shared/api'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { AccountsRoster } from './AccountsRoster'
import { setAccountCardArt } from './accountCardArt'
import { CARD_ARTWORK, cardArtworkUrl } from './card-art/catalogue'

describe('Accounts holdings column mapping', () => {
  it('shows saved card faces, synchronizes changes and falls back when artwork fails or resets', () => {
    const accounts: AccountResponse[] = ['art-roster-one', 'art-roster-two'].map((id) => ({
      id,
      name: id,
      type: 'asset',
      currency_code: 'HKD',
      current_balance: 0,
      include_net_worth: true,
    }))
    const first = CARD_ARTWORK[0]
    const second = CARD_ARTWORK[1]
    render(
      <MemoryRouter>
        <AccountsRoster accounts={accounts} reportingCurrency="HKD" />
      </MemoryRouter>
    )
    const row = screen.getByRole('link', { name: `Open ${accounts[0].id}` })
    const other = screen.getByRole('link', { name: `Open ${accounts[1].id}` })
    expect(row.querySelector('[data-card-thumbnail]')).toHaveAttribute(
      'data-card-thumbnail',
      'default'
    )
    act(() => setAccountCardArt(accounts[0].id, first.id))
    expect(row.querySelector('img')).toHaveAttribute('src', cardArtworkUrl(first))
    expect(other.querySelector('[data-card-thumbnail]')).toHaveAttribute(
      'data-card-thumbnail',
      'default'
    )
    fireEvent.error(row.querySelector('img')!)
    expect(row.querySelector('[data-card-thumbnail]')).toHaveAttribute(
      'data-card-thumbnail',
      'default'
    )
    act(() => setAccountCardArt(accounts[0].id, second.id))
    expect(row.querySelector('img')).toHaveAttribute('src', cardArtworkUrl(second))
    act(() => setAccountCardArt(accounts[0].id, null))
    expect(row.querySelector('[data-card-thumbnail]')).toHaveAttribute(
      'data-card-thumbnail',
      'default'
    )
  })

  it('draws each utilization from its own percentage, with empty and full endpoints', () => {
    const percentages = [30.66, 0, 25.22, 75, 100, 179.15]
    const accounts: AccountResponse[] = percentages.map((percent, index) => ({
      id: `card-${index}`,
      name: `Card ${index}`,
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: 0,
      include_net_worth: true,
      card_network: 'visa',
      credit_card: { utilization_pct: percent },
    }))
    render(
      <MemoryRouter>
        <AccountsRoster accounts={accounts} reportingCurrency="HKD" />
      </MemoryRouter>
    )
    for (const [index, percent] of percentages.entries()) {
      const row = screen.getByRole('link', { name: `Open Card ${index}` }).closest('tr')!
      expect(within(row).getByText(`${percent.toFixed(2)}%`)).toBeInTheDocument()
      const pie = row.querySelector('.vestry-holdings-allocation-icon')!
      const path = pie.querySelector('path')
      expect(pie.querySelector('circle[fill="none"]')).toHaveAttribute('r', '6.5')
      if (percent === 0) {
        expect(path).toBeNull()
        expect(pie.querySelector('circle[fill="currentColor"]')).toBeNull()
      } else if (percent >= 100) {
        expect(path).toBeNull()
        expect(pie.querySelector('circle[fill="currentColor"]')).toHaveAttribute('r', '4.75')
      } else {
        const arc = path?.getAttribute('d')?.match(/A4\.75 4\.75 0 ([01]) 1 ([\d.-]+) ([\d.-]+)Z/)
        expect(arc).not.toBeNull()
        expect(Number(arc![1])).toBe(percent > 50 ? 1 : 0)
        const angle = Math.atan2(Number(arc![2]) - 8, 8 - Number(arc![3]))
        const drawnPercent = (((angle + 2 * Math.PI) % (2 * Math.PI)) / (2 * Math.PI)) * 100
        expect(drawnPercent).toBeCloseTo(percent, 2)
      }
    }
  })

  it('renders canonical changes as signed amounts and reference percentage pills', () => {
    const account: AccountResponse = {
      id: 'card',
      name: 'Visa Gold',
      type: 'credit_card',
      currency_code: 'HKD',
      current_balance: -125,
      current_balance_reporting: -125,
      include_net_worth: true,
      card_network: 'visa',
      credit_card: { utilization_pct: 12.5 },
      last_activity_date: '2026-09-05',
      balance_changes: {
        as_of: '2026-09-05',
        currency: 'HKD',
        since: '2026-08-01',
        today_amount: -2.5,
        today_percent: -1.25,
        all_time_amount: 15,
        all_time_percent: 25,
      },
    }
    const { rerender } = render(
      <MemoryRouter>
        <AccountsRoster accounts={[account]} reportingCurrency="HKD" />
      </MemoryRouter>
    )
    const row = screen.getByRole('link', { name: 'Open Visa Gold' }).closest('tr')!
    expect(row.querySelectorAll('td')).toHaveLength(8)
    expect(row.querySelector('code')).toHaveTextContent('Credit cards')
    expect(within(row).getByText('12.50%')).toBeInTheDocument()
    const pie = row.querySelector('.vestry-holdings-allocation-icon')
    expect(pie).toHaveAttribute('viewBox', '0 0 16 16')
    expect(pie).toHaveAttribute('width', '13')
    expect(pie?.querySelector('circle')).toHaveAttribute('fill', 'none')
    expect(pie?.querySelector('circle')).toHaveAttribute('stroke-width', '2')
    expect(pie?.querySelector('path')).toHaveAttribute('fill', 'currentColor')
    expect(pie?.querySelector('path')).not.toHaveAttribute('fill-rule', 'evenodd')
    const today = within(row).getByLabelText('-1.25%')
    expect(today).toHaveClass('vestry-holdings-return-tag')
    expect(today.parentElement).toHaveAttribute('data-tone', 'negative')
    expect(today.parentElement).toHaveTextContent('-2.50 HKD')
    expect(within(row).getByLabelText('-2.50 HKD').children[1]).toHaveClass('text-[0.78em]')
    const total = within(row).getByLabelText('25.00%')
    expect(total.parentElement).toHaveAttribute('data-tone', 'positive')
    expect(total.parentElement).toHaveTextContent('+15.00 HKD')

    rerender(
      <MemoryRouter>
        <AccountsRoster
          accounts={[{ ...account, balance_changes: null }]}
          reportingCurrency="HKD"
        />
      </MemoryRouter>
    )
    expect(screen.getAllByTitle('Balance change unavailable')).toHaveLength(2)
    expect(screen.queryByLabelText('25.00%')).toBeNull()
  })
})
