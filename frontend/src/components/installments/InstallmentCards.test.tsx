import type { InstallmentResponse } from '@/shared/api/generated/model'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { InstallmentCards } from './InstallmentCards'

const INSTALLMENT: InstallmentResponse = {
  id: 'installment_1',
  name: 'Kyoto/2026',
  amount_basis: 'repayment_total',
  amount: 360,
  fee_basis: 'none',
  currency: 'HKD',
  frequency: 'monthly',
  installments_total: 6,
  installments_paid: 2,
  repayment_total: 360,
  principal_total: 360,
  fee_total: 0,
  fee_per_period: 0,
  regular_payment_amount: 60,
  final_payment_amount: 60,
  paid_amount: 120,
  remaining_amount: 240,
  start_date: '2026-06-01',
  next_due_date: '2026-08-01',
  account_id: 'account_1',
  origin: 'manual',
  progress_basis: 'posted_transactions',
  contract_version: 2,
  status: 'active',
  auto_post: false,
  exclude_from_budget: false,
  exclude_from_ei: false,
}

describe('InstallmentCards', () => {
  it('uses the shared card surface and MoneyParts amount presentation', () => {
    const { container } = render(
      <InstallmentCards
        installments={[INSTALLMENT]}
        accountNameById={new Map([['account_1', 'Visa Gold']])}
        onEdit={vi.fn()}
      />
    )

    const card = container.firstElementChild?.firstElementChild
    expect(card).toHaveClass('rounded-[18px]')
    expect(card).toHaveClass('overflow-visible')
    expect(card).not.toHaveClass('overflow-hidden')
    expect(screen.getByLabelText('120.00 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('240.00 HKD')).toBeInTheDocument()
  })

  it('opens editing from the card without separate edit or arrow controls', () => {
    const onEdit = vi.fn()
    render(
      <InstallmentCards
        installments={[INSTALLMENT]}
        accountNameById={new Map([['account_1', 'Visa Gold']])}
        onEdit={onEdit}
      />
    )

    expect(screen.queryByText('Edit')).not.toBeInTheDocument()
    const card = screen.getByRole('button', { name: 'Edit Kyoto/2026' })
    fireEvent.click(card)
    expect(onEdit).toHaveBeenCalledWith(INSTALLMENT)

    onEdit.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Show progress details' }))
    expect(onEdit).not.toHaveBeenCalled()
  })

  it('uses the contractual total for the final-period rounding remainder', () => {
    render(
      <InstallmentCards
        installments={[
          {
            ...INSTALLMENT,
            amount: 3013.59,
            repayment_total: 3013.59,
            installments_total: 6,
            installments_paid: 6,
            regular_payment_amount: 502.27,
            final_payment_amount: 502.24,
            paid_amount: 3013.59,
            remaining_amount: 0,
            status: 'completed',
          },
        ]}
        accountNameById={new Map([['account_1', 'Visa Gold']])}
        onEdit={vi.fn()}
      />
    )

    expect(screen.getByLabelText('3,013.59 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('0.00 HKD')).toBeInTheDocument()
  })

  it('displays ISO currency minor units without forcing two decimals', () => {
    render(
      <InstallmentCards
        installments={[
          {
            ...INSTALLMENT,
            currency: 'CLF',
            amount: 1.0001,
            repayment_total: 1.0001,
            installments_total: 3,
            installments_paid: 1,
            regular_payment_amount: 0.3334,
            final_payment_amount: 0.3333,
            paid_amount: 0.3334,
            remaining_amount: 0.6667,
          },
        ]}
        accountNameById={new Map([['account_1', 'Card']])}
        onEdit={vi.fn()}
      />
    )

    expect(screen.getByLabelText('0.3334 CLF')).toBeInTheDocument()
    expect(screen.getByLabelText('0.6667 CLF')).toBeInTheDocument()
  })
})
