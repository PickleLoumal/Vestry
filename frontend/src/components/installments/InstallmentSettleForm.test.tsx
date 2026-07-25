import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AccountResponse, CategoryResponse } from '@/shared/api/generated/model'

import { InstallmentSettleForm } from './InstallmentSettleForm'

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))

const ACCOUNTS: AccountResponse[] = [
  {
    id: 'acct-cash',
    name: 'Cash wallet',
    type: 'asset',
    currency_code: 'HKD',
    account_role: 'cash',
  } as AccountResponse,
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
    expect(screen.getByText('Include due periods when Run auto-post is used')).toBeInTheDocument()

    await user.type(screen.getByLabelText('Installment name'), 'March statement installment')
    await user.type(screen.getByLabelText('Total repayment'), '3000')
    await user.type(screen.getByLabelText('Per-period amount'), '1000')
    await user.type(screen.getByLabelText('Statement amount'), '3000')
    await user.click(screen.getByRole('button', { name: '3' }))
    await user.click(screen.getByRole('button', { name: 'Preview confirmation' }))

    await waitFor(() => expect(onPreview).toHaveBeenCalledTimes(1))
    expect(onPreview).toHaveBeenCalledWith(
      expect.objectContaining({
        installments_total: 3,
        account_id: 'acct-card',
        exclude_from_budget: true,
        exclude_from_ei: true,
        conversion_context: expect.objectContaining({
          statement_amount: 3000,
        }),
      })
    )
  })

  it('keeps an inconsistent cash contract in the draft', async () => {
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

    await user.type(screen.getByLabelText('Installment name'), 'Broken plan')
    await user.type(screen.getByLabelText('Total repayment'), '3000')
    await user.type(screen.getByLabelText('Per-period amount'), '1033')
    await user.type(screen.getByLabelText('Statement amount'), '3000')
    await user.click(screen.getByRole('button', { name: '3' }))
    await user.click(screen.getByRole('button', { name: 'Preview confirmation' }))

    expect(await screen.findByText(/must match the contractual total/i)).toBeInTheDocument()
    expect(onPreview).not.toHaveBeenCalled()
  })

  it('requires a statement amount before accepting statement dates or notes', async () => {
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

    await user.type(screen.getByLabelText('Installment name'), 'March statement installment')
    await user.type(screen.getByLabelText('Total repayment'), '3000')
    await user.type(screen.getByLabelText('Per-period amount'), '1000')
    await user.type(screen.getByLabelText('Source transaction ID'), 'transaction-1')
    await user.type(screen.getByLabelText('Statement note'), 'March statement')
    await user.click(screen.getByRole('button', { name: '3' }))
    await user.click(screen.getByRole('button', { name: 'Preview confirmation' }))

    expect(await screen.findByText(/enter the statement amount before adding/i)).toBeInTheDocument()
    expect(onPreview).not.toHaveBeenCalled()
  })

  it('uses the selected currency minor unit as every money input step', () => {
    render(
      <InstallmentSettleForm
        open
        accounts={[
          {
            ...ACCOUNTS[1],
            id: 'acct-kwd',
            currency_code: 'KWD',
          } as AccountResponse,
        ]}
        categories={CATEGORIES}
        initialValue={{ currency: 'KWD' }}
        onClose={vi.fn()}
        onPreview={vi.fn()}
      />
    )

    for (const label of [
      'Total repayment',
      'Original amount',
      'Per-period amount',
      'Statement amount',
    ]) {
      expect(screen.getByLabelText(label)).toHaveAttribute('step', '0.001')
    }
  })
})
