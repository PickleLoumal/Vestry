import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AccountResponse, CategoryResponse } from '@/shared/api/generated/model'

import { InstallmentCreateForm } from './InstallmentCreateForm'

vi.mock('@/components/accounts/accountPreviewApi', () => ({
  useAccountPreview: () => ({ data: undefined, isError: false, isFetching: false }),
}))

const ACCOUNTS: AccountResponse[] = [
  {
    id: 'acct-card',
    name: 'Pluse HKD',
    type: 'credit_card',
    currency_code: 'HKD',
    account_role: 'credit_card',
  } as AccountResponse,
]
const CATEGORIES: CategoryResponse[] = [
  { id: 'cat-travel', name: 'Travel', type: 'expense' } as CategoryResponse,
]

describe('InstallmentCreateForm', () => {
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

  it('keeps statement linkage fields hidden during ordinary creation', () => {
    render(
      <InstallmentCreateForm
        open
        accounts={ACCOUNTS}
        categories={CATEGORIES}
        onClose={vi.fn()}
        onPreview={vi.fn()}
      />
    )

    expect(screen.queryByLabelText('Statement principal')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Source transaction ID')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Statement start')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Statement end')).not.toBeInTheDocument()
  })

  it('offers an existing credit-card account and adopts its currency', async () => {
    render(
      <InstallmentCreateForm
        open
        accounts={ACCOUNTS}
        categories={CATEGORIES}
        onClose={vi.fn()}
        onPreview={vi.fn()}
      />
    )

    expect(await screen.findByRole('combobox', { name: 'Liability account' })).toHaveTextContent(
      'Pluse HKD'
    )
    expect(
      screen.queryByText(/create a liability or credit card account first/i)
    ).not.toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Currency' })).toHaveTextContent('HKD')
  })

  it('submits principal plus a period fee without recalculating it in the browser', async () => {
    const onPreview = vi.fn()
    const user = userEvent.setup()

    render(
      <InstallmentCreateForm
        open
        accounts={ACCOUNTS}
        categories={CATEGORIES}
        initialValue={{
          name: '2026年6月分期',
          amount_basis: 'principal_total',
          amount: 2963.8,
          fee_basis: 'per_period',
          fee_amount: 8.3,
          currency: 'HKD',
          frequency: 'monthly',
          installments_total: 6,
          start_date: '2026-06-18',
          account_id: 'acct-card',
          category_id: 'cat-travel',
        }}
        onClose={vi.fn()}
        onPreview={onPreview}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Preview contract' }))

    await waitFor(() => expect(onPreview).toHaveBeenCalledTimes(1))
    expect(onPreview).toHaveBeenCalledWith(
      expect.objectContaining({
        amount_basis: 'principal_total',
        amount: 2963.8,
        fee_basis: 'per_period',
        fee_amount: 8.3,
        installments_total: 6,
        start_date: '2026-06-18',
      })
    )
  })

  it('requires statement principal before accepting statement metadata', async () => {
    const onPreview = vi.fn()
    const user = userEvent.setup()
    render(
      <InstallmentCreateForm
        open
        accounts={ACCOUNTS}
        categories={CATEGORIES}
        initialValue={{
          name: 'Statement plan',
          amount_basis: 'repayment_total',
          amount: 3000,
          fee_basis: 'none',
          conversion_context: {},
          currency: 'HKD',
          installments_total: 3,
          start_date: '2026-08-01',
          account_id: 'acct-card',
        }}
        onClose={vi.fn()}
        onPreview={onPreview}
      />
    )

    await user.type(screen.getByLabelText('Statement note'), 'July statement')
    await user.click(screen.getByRole('button', { name: 'Preview contract' }))

    expect(await screen.findByText(/require a statement principal amount/i)).toBeInTheDocument()
    expect(onPreview).not.toHaveBeenCalled()
  })
})
