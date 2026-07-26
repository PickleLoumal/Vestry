import type { InstallmentResponse } from '@/shared/api/generated/model'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { InstallmentEditDialog } from './InstallmentEditDialog'

const INSTALLMENT = {
  id: 'installment-1',
  name: 'Laptop plan',
  amount_basis: 'principal_total',
  amount: 3000,
  fee_basis: 'total',
  fee_amount: 99,
  repayment_total: 3099,
  principal_total: 3000,
  regular_payment_amount: 1033,
  final_payment_amount: 1033,
  paid_amount: 1033,
  remaining_amount: 2066,
  total_amount: 3099,
  original_amount: 3000,
  currency: 'HKD',
  frequency: 'monthly',
  installments_total: 3,
  installments_paid: 1,
  installment_amount: 1033,
  fee_total: 99,
  fee_per_period: 33,
  contract_version: 2,
  repair_reason: null,
  origin: 'manual',
  origin_metadata: {},
  progress_basis: 'posted_transactions',
  start_date: '2026-04-10',
  next_due_date: '2026-05-10',
  account_id: 'account-1',
  status: 'active',
  auto_post: true,
  exclude_from_budget: true,
  exclude_from_ei: true,
  notes: null,
} as InstallmentResponse

describe('InstallmentEditDialog', () => {
  it('only edits metadata and auto-post, never the financial contract', async () => {
    const onSubmit = vi.fn()
    const user = userEvent.setup()

    render(
      <InstallmentEditDialog
        installment={INSTALLMENT}
        open
        onOpenChange={vi.fn()}
        onSubmit={onSubmit}
      />
    )

    expect(screen.queryByLabelText('Per-period amount')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Next due date')).not.toBeInTheDocument()
    expect(screen.queryByText('Exclude from budget analytics')).not.toBeInTheDocument()
    expect(screen.getByText('Automatic posting')).toBeInTheDocument()

    const name = screen.getByLabelText('Plan name')
    await user.clear(name)
    await user.type(name, 'Laptop contract')
    await user.type(screen.getByLabelText('Notes'), 'Issuer ref 123')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    expect(onSubmit).toHaveBeenCalledWith({
      name: 'Laptop contract',
      auto_post: true,
      notes: 'Issuer ref 123',
    })
  })
})
