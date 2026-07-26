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
    amount_basis: 'repayment_total',
    amount: totalAmount,
    fee_basis: 'none',
    currency,
    frequency: 'monthly',
    installments_total: 3,
    installments_paid: 0,
    repayment_total: totalAmount,
    principal_total: totalAmount,
    fee_total: 0,
    fee_per_period: 0,
    regular_payment_amount: installmentAmount,
    final_payment_amount: installmentAmount,
    paid_amount: 0,
    remaining_amount: totalAmount,
    start_date: '2026-08-01',
    next_due_date: '2026-08-01',
    account_id: `account-${id}`,
    origin: 'manual',
    progress_basis: 'posted_transactions',
    contract_version: 2,
    status: 'active',
    auto_post: false,
    exclude_from_budget: false,
    exclude_from_ei: false,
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
