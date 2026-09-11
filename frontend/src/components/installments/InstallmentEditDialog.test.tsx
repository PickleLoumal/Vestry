import type { AccountResponse, InstallmentResponse } from '@/shared/api/generated/model'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { InstallmentEditDialog } from './InstallmentEditDialog'

const preview = vi.hoisted(() => vi.fn())
vi.mock('./api', () => ({ previewInstallmentUpdate: preview }))
vi.mock('@/components/accounts/accountPreviewApi', () => ({
  useAccountPreview: () => ({ data: undefined, isError: false, isFetching: false }),
}))
const ACCOUNTS = [
  { id: 'account-1', name: 'Card', type: 'credit_card', currency_code: 'HKD' } as AccountResponse,
]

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
  it('previews full terms before saving and preserves billed progress', async () => {
    preview.mockResolvedValue({ ...INSTALLMENT, edit_revision: 0, schedule: [] })
    const onSubmit = vi.fn()
    const user = userEvent.setup()

    render(
      <InstallmentEditDialog
        installment={INSTALLMENT}
        accounts={ACCOUNTS}
        categories={[]}
        open
        onOpenChange={vi.fn()}
        onSubmit={onSubmit}
      />
    )

    expect(screen.getByRole('textbox', { name: 'Amount' })).toBeInTheDocument()
    expect(screen.getByLabelText('First due date')).toBeInTheDocument()
    expect(screen.getByText('Exclude from budget analytics')).toBeInTheDocument()
    expect(screen.queryByLabelText('Record payment 1 on')).not.toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Currency' })).toBeDisabled()
    expect(screen.getByText('Automatic posting')).toBeInTheDocument()

    const name = screen.getByLabelText('Installment name')
    await user.clear(name)
    await user.type(name, 'Laptop contract')
    await user.type(screen.getByLabelText('Notes'), 'Issuer ref 123')
    await user.type(screen.getByLabelText('Tags'), 'travel, equipment')
    await user.clear(screen.getByLabelText('Fee amount'))
    await user.type(screen.getByLabelText('Fee amount'), '120')
    await user.click(screen.getByRole('button', { name: 'Preview contract' }))
    expect(onSubmit).not.toHaveBeenCalled()
    expect(preview).toHaveBeenCalledWith(
      'installment-1',
      expect.objectContaining({
        expected_revision: 0,
        expected_installments_paid: 1,
        terms: expect.objectContaining({
          name: 'Laptop contract',
          amount: 3000,
          fee_amount: 120,
          installments_paid: 1,
          account_id: 'account-1',
          tags: ['travel', 'equipment'],
          notes: 'Issuer ref 123',
        }),
      })
    )
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    expect(onSubmit).toHaveBeenCalledWith(preview.mock.calls[0][1])
  })

  it('keeps completed-plan metadata editable without changing its financial terms', async () => {
    preview.mockClear()
    const completed = { ...INSTALLMENT, status: 'completed' as const, installments_paid: 3 }
    preview.mockResolvedValue({ ...completed, edit_revision: 0, schedule: [] })
    const user = userEvent.setup()
    render(
      <InstallmentEditDialog
        installment={completed}
        accounts={ACCOUNTS}
        categories={[]}
        open
        onOpenChange={vi.fn()}
        onSubmit={vi.fn()}
      />
    )
    expect(screen.getByRole('textbox', { name: 'Amount' })).toBeDisabled()
    expect(screen.getByRole('combobox', { name: 'Tenor' })).toBeDisabled()
    await user.type(screen.getByLabelText('Notes'), 'Archived reference')
    await user.click(screen.getByRole('button', { name: 'Preview contract' }))
    expect(preview).toHaveBeenCalledWith('installment-1', {
      name: 'Laptop plan',
      notes: 'Archived reference',
      auto_post: true,
      expected_revision: 0,
      expected_installments_paid: 3,
    })
    expect(await screen.findByRole('button', { name: 'Save changes' })).toBeInTheDocument()
  })
})
