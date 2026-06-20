import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AccountResponse, CategoryResponse } from '@/shared/api/generated/model'

import { InstallmentSettleForm } from './InstallmentSettleForm'

const ACCOUNTS: AccountResponse[] = [
  {
    id: 'acct-card',
    name: 'HSBC Premier Mastercard',
    type: 'liability',
    currency_code: 'HKD',
    account_role: 'credit_card',
  } as AccountResponse,
]

const CATEGORIES: CategoryResponse[] = [
  {
    id: 'cat-travel',
    name: 'Travel',
    type: 'expense',
  } as CategoryResponse,
]

describe('InstallmentSettleForm', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      }
    )
  })

  it('renders preset tenor options and submits statement conversion payload', async () => {
    const onPreview = vi.fn()
    const user = userEvent.setup()

    render(
      <InstallmentSettleForm
        open
        accounts={ACCOUNTS}
        categories={CATEGORIES}
        onClose={vi.fn()}
        onPreview={onPreview}
      />
    )

    expect(screen.getByRole('button', { name: '3' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '6' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '12' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '24' })).toBeInTheDocument()

    await user.type(screen.getByLabelText('Installment name'), 'March statement installment')
    await user.type(screen.getByLabelText('Total repayment'), '3099')
    await user.type(screen.getByLabelText('Per-period amount'), '1033')
    await user.type(screen.getByLabelText('Statement amount'), '3000')
    await user.click(screen.getByRole('button', { name: 'Preview confirmation' }))

    await waitFor(() => expect(onPreview).toHaveBeenCalledTimes(1))
    expect(onPreview).toHaveBeenCalledWith(
      expect.objectContaining({
        installments_total: 12,
        account_id: 'acct-card',
        exclude_from_budget: true,
        exclude_from_ei: true,
        conversion_context: expect.objectContaining({
          statement_amount: 3000,
        }),
      })
    )
  })
})
