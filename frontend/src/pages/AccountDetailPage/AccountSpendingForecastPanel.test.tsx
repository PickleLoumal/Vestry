import type { AccountResponse } from '@/shared/api'
import { spendingForecast } from '@/test/fixtures/spendingForecast'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AccountSpendingForecast } from './AccountSpendingForecastPanel'

const mocks = vi.hoisted(() => ({ query: vi.fn(), chart: vi.fn() }))
vi.mock('@/shared/api/budgetPlan', () => ({ useSpendingForecast: mocks.query }))
vi.mock('@/components/budgeting/BudgetSpendingChart', () => ({
  BudgetSpendingChart: (props: unknown) => {
    mocks.chart(props)
    return null
  },
}))

const account: AccountResponse = {
  id: 'card',
  name: 'Card',
  type: 'credit_card',
  currency_code: 'USD',
  current_balance: -1,
  include_net_worth: true,
}

describe('account spending forecast', () => {
  it('renders the backend amount, currency and dated outlook unchanged', () => {
    mocks.query.mockReturnValue({ data: spendingForecast, isPending: false })
    render(<AccountSpendingForecast account={account} />)
    expect(mocks.query).toHaveBeenCalledWith('card')
    expect(screen.getByLabelText('40,000.00 HKD')).toBeInTheDocument()
    expect(screen.getByText('HKD')).toBeInTheDocument()
    expect(screen.queryByText('USD')).not.toBeInTheDocument()
    expect(mocks.chart.mock.calls.at(-1)?.[0]).toMatchObject({
      data: spendingForecast.series[0].points,
      today: '2026-08',
      pace: 12345.67,
    })
  })

  it('keeps an unavailable forecast unavailable instead of deriving one from the account', () => {
    mocks.query.mockReturnValue({ data: undefined, isPending: false })
    render(<AccountSpendingForecast account={account} />)
    expect(screen.getByText('—')).toBeInTheDocument()
    expect(screen.getByText('Not enough spending history to estimate.')).toBeInTheDocument()
  })
})
