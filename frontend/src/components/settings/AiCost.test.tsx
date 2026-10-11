import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { AiCostSummary, AiCurrencyProvider, AiMoney } from './AiCost'

describe('AI reporting amounts', () => {
  it('shows one combined cost in the amount and tooltip, retaining missing-price status', () => {
    render(
      <AiCurrencyProvider value={{ currency: 'HKD', rate: 7.8 }}>
        <AiCostSummary
          totals={{
            actual_cost_usd_ticks: 5_000_000_000,
            estimated_cost_usd_ticks: 10_000_000_000,
            costed_requests: 2,
            estimated_cost_requests: 1,
            missing_cost_requests: 3,
          }}
        />
      </AiCurrencyProvider>
    )
    const amount = screen.getByTitle('Cost 11.70 HKD · Partial total: 3 unpriced')
    expect(amount).toHaveTextContent(/^11.70 HKD$/)
    expect(screen.getAllByText('HKD')).toHaveLength(1)
  })
  it('does not call entirely unpriced requests free', () => {
    render(
      <AiCurrencyProvider value={{ currency: 'USD', rate: 1 }}>
        <AiCostSummary
          totals={{
            actual_cost_usd_ticks: 0,
            estimated_cost_usd_ticks: 0,
            costed_requests: 0,
            missing_cost_requests: 3,
          }}
        />
      </AiCurrencyProvider>
    )
    expect(screen.getByText('—')).toBeVisible()
    expect(screen.queryByText('Free')).not.toBeInTheDocument()
  })
  it('updates both amount and unit when account currency changes', () => {
    const { rerender } = render(
      <AiCurrencyProvider value={{ currency: 'HKD', rate: 7.8 }}>
        <AiMoney usd={10} />
      </AiCurrencyProvider>
    )
    expect(screen.getByText('78')).toBeVisible()
    rerender(
      <AiCurrencyProvider value={{ currency: 'EUR', rate: 0.91 }}>
        <AiMoney usd={10} />
      </AiCurrencyProvider>
    )
    expect(screen.getByText('9')).toBeVisible()
    expect(screen.getByText('EUR')).toBeVisible()
    expect(screen.queryByText('HKD')).not.toBeInTheDocument()
  })
  it('does not invent a conversion when FX is missing', () => {
    render(
      <AiCurrencyProvider value={{ currency: 'HKD', rate: null }}>
        <AiMoney usd={10} />
      </AiCurrencyProvider>
    )
    expect(screen.getByText('—')).toBeVisible()
  })
})
