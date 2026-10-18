import type { AccountResponse } from '@/shared/api'
import { render as renderTree, screen, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { describe, expect, it } from 'vitest'
import { AccountCardInformation } from './AccountDetailsSidebar'

function render(children: ReactNode) {
  return renderTree(
    <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
  )
}

const account: AccountResponse = {
  id: 'card',
  name: 'HSBC Mastercard',
  type: 'credit_card',
  currency_code: 'HKD',
  current_balance: -100,
  include_net_worth: true,
  card_network: 'mastercard',
  credit_card: {
    statement_day: 20,
    payment_due_day: 15,
    current_statement_date: '2026-10-14',
    current_payment_due_date: '2026-11-08',
  },
}

describe('AccountDetailsSidebar current cycle', () => {
  it('displays the server cycle dates rather than deriving them from the recurring days', () => {
    render(<AccountCardInformation account={account} />)
    expect(screen.getByText('Oct 14th')).toHaveAttribute('datetime', '2026-10-14')
    expect(screen.getByText('Nov 8th')).toHaveAttribute('datetime', '2026-11-08')
    expect(screen.queryByText('Statement day')).not.toBeInTheDocument()
    expect(screen.queryByText('Payment due day')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit statement date' })).toBeInTheDocument()
  })

  it('makes both years explicit for a cycle spanning New Year', () => {
    render(
      <AccountCardInformation
        account={{
          ...account,
          credit_card: {
            current_statement_date: '2026-12-21',
            current_payment_due_date: '2027-01-20',
          },
        }}
      />
    )
    expect(screen.getByText('Dec 21st, 2026')).toBeInTheDocument()
    expect(screen.getByText('Jan 20th, 2027')).toBeInTheDocument()
  })

  it('does not invent a cycle when dates are missing or invalid', () => {
    render(
      <AccountCardInformation
        account={{
          ...account,
          credit_card: {
            statement_day: 20,
            current_statement_date: null,
            current_payment_due_date: 'invalid',
          },
        }}
      />
    )
    const cycle = screen.getByText('Current cycle').parentElement!
    expect(cycle.querySelector('time')).toBeNull()
    expect(cycle.textContent).toBe('Current cycle——')
  })

  it('opens each date independently with the existing calendar picker', () => {
    render(<AccountCardInformation account={account} />)
    const start = screen.getByRole('button', { name: 'Edit statement date' })
    const end = screen.getByRole('button', { name: 'Edit payment due date' })
    fireEvent.click(start)
    expect(start).toHaveAttribute('aria-expanded', 'true')
    expect(end).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
    fireEvent.click(end)
    expect(start).toHaveAttribute('aria-expanded', 'false')
    expect(end).toHaveAttribute('aria-expanded', 'true')
  })

  it('does not expose credit-card cycle metadata on ordinary accounts', () => {
    render(<AccountCardInformation account={{ ...account, type: 'asset' }} />)
    expect(screen.queryByText('Current cycle')).not.toBeInTheDocument()
    expect(screen.getByText('Asset')).toBeInTheDocument()
  })
})

it('uses colored account artwork while retaining the utilization indicator', () => {
  const { container } = render(<AccountCardInformation account={{ ...account, credit_card: { ...account.credit_card, utilization_pct: 29.7 } }} />)
  for (const id of ['fin_billfold', 'fin_payment_card', 'fin_credit_facility_candidate_c1', 'ui_calendar_move_left', 'ui_calendar_move']) {
    const icon = container.querySelector(`[data-vestry-icon="${id}"]`) as HTMLElement
    expect(icon).not.toBeNull()
    expect(icon).toHaveAttribute('data-vestry-icon', id)
  }
  expect(screen.getByText('29.7%')).toBeInTheDocument()
  expect(screen.getByText('Utilization').parentElement?.querySelector('svg')).not.toBeNull()
})
