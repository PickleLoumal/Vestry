import type { AccountResponse } from '@/shared/api'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { AccountsRoster } from '@/components/accounts/AccountsRoster'
import { AccountsSummaryKpiRow } from '@/components/accounts/AccountsSummaryKpiRow'

import { AccountForm } from './index'

function renderCreateForm(onSubmit = vi.fn()) {
  render(<AccountForm account={null} accounts={[]} onSubmit={onSubmit} onCancel={vi.fn()} />)
  return onSubmit
}

async function selectOption(label: string, option: string) {
  await userEvent.click(screen.getByLabelText(label))
  await userEvent.click(screen.getByRole('option', { name: option }))
}

describe('AccountForm currency precision', () => {
  it('uses the JPY quantum and rejects a fractional opening balance', async () => {
    const onSubmit = renderCreateForm()
    await userEvent.type(screen.getByLabelText('Account name'), 'JPY cash')
    await selectOption('Currency', 'JPY')

    const openingBalance = screen.getByLabelText('Opening balance')
    expect(openingBalance).toHaveAttribute('step', '1')
    await userEvent.clear(openingBalance)
    await userEvent.type(openingBalance, '100.5')
    await userEvent.click(screen.getByRole('button', { name: 'Save account' }))

    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Opening balance must use at most 0 decimal places for JPY.'
    )
  })

  it('preserves a valid CLF opening balance without rounding', async () => {
    const onSubmit = renderCreateForm()
    await userEvent.type(screen.getByLabelText('Account name'), 'CLF cash')
    await selectOption('Currency', 'CLF')

    const openingBalance = screen.getByLabelText('Opening balance')
    expect(openingBalance).toHaveAttribute('step', '0.0001')
    await userEvent.clear(openingBalance)
    await userEvent.type(openingBalance, '1.2345')
    await userEvent.click(screen.getByRole('button', { name: 'Save account' }))

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        currencyCode: 'CLF',
        openingBalance: 1.2345,
      })
    )
  })

  it('applies KWD precision to every editable credit-card amount', async () => {
    const account = {
      id: 'card-1',
      name: 'Kuwait card',
      type: 'liability',
      subtype: 'credit_card',
      currency_code: 'KWD',
      current_balance: -10.123,
      include_net_worth: true,
      notes: null,
      card_network: 'visa',
      card_last4: '1234',
      credit_card: {
        issuer: 'Issuer',
        credit_limit: 1000.123,
        minimum_payment_rule: 'fixed_amount',
        minimum_payment_fixed_amount: 10.123,
        autopay_mode: 'off',
      },
    } as AccountResponse

    render(<AccountForm account={account} accounts={[]} onSubmit={vi.fn()} onCancel={vi.fn()} />)

    expect(screen.getByLabelText('Credit limit')).toHaveAttribute('step', '0.001')
    expect(screen.getByLabelText('Fixed minimum payment amount')).toHaveAttribute('step', '0.001')
  })
})

describe('AccountsPage currency display', () => {
  it('shows account balances with the source and reporting currencies minor units', () => {
    const account = {
      id: 'clf-1',
      name: 'CLF account',
      type: 'asset',
      subtype: 'cash',
      currency_code: 'CLF',
      current_balance: 1.2345,
      current_balance_reporting: 10.123,
      include_net_worth: true,
      notes: null,
      card_network: 'generic',
      card_last4: null,
      credit_card: null,
    } as AccountResponse

    render(
      <MemoryRouter>
        <AccountsRoster accounts={[account]} reportingCurrency="KWD" />
      </MemoryRouter>
    )

    expect(screen.getAllByLabelText('10.123 KWD').length).toBeGreaterThan(0)
    expect(screen.getByLabelText('1.2345 CLF')).toBeInTheDocument()
  })

  it('uses reporting-currency precision in account summary KPIs', () => {
    render(
      <AccountsSummaryKpiRow
        reportingCurrency="KWD"
        netWorth={1.234}
        liquidAssets={0.123}
        burnRate={0.001}
        runwayMonths={null}
        runwayStatus={null}
        momChange={null}
      />
    )

    expect(screen.getByLabelText('1.234 KWD')).toBeInTheDocument()
    expect(screen.getByLabelText('0.123 KWD')).toBeInTheDocument()
    expect(screen.getByLabelText('−0.001 KWD')).toBeInTheDocument()
  })
})
