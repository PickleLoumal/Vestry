import type { InstallmentResponse, MarketQuote } from '@/shared/api/generated/model'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { InstallmentStatRail } from './InstallmentStatRail'

const FX_RATES: MarketQuote[] = [
  {
    symbol: 'HKD=X',
    label: 'USD/HKD',
    price: 7.8,
    change_percent: 0,
    trend: 'flat',
  },
]

function installment(
  id: string,
  currency: string,
  installmentAmount: number,
  totalAmount: number
): InstallmentResponse {
  return {
    id,
    name: id,
    total_amount: totalAmount,
    currency,
    frequency: 'monthly',
    installments_total: 3,
    installments_paid: 0,
    installment_amount: installmentAmount,
    start_date: '2026-08-01',
    next_due_date: '2026-08-01',
    account_id: `account-${id}`,
    status: 'active',
  }
}

describe('InstallmentStatRail', () => {
  it('converts every monetary KPI into the reporting currency before summing', () => {
    render(
      <InstallmentStatRail
        installments={[
          installment('HKD plan', 'HKD', 100, 300),
          installment('USD plan', 'USD', 10, 30),
        ]}
        baseCurrency="HKD"
        fxRates={FX_RATES}
      />
    )

    expect(screen.getByLabelText('178.00 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('534.00 HKD')).toBeInTheDocument()
  })

  it('does not present an unconverted foreign amount as reporting currency', () => {
    render(
      <InstallmentStatRail
        installments={[installment('JPY plan', 'JPY', 1000, 3000)]}
        baseCurrency="HKD"
      />
    )

    expect(screen.getAllByText('FX pending')).toHaveLength(2)
    expect(screen.queryByLabelText('1,000.00 HKD')).not.toBeInTheDocument()
  })
})
