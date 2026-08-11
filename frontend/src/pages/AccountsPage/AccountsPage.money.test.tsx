import type { AccountResponse } from '@/shared/api'
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { AccountsRoster } from '@/components/accounts/AccountsRoster'
import { AccountsSummaryKpiRow } from '@/components/accounts/AccountsSummaryKpiRow'

import { AccountForm } from './index'

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD', ledger: null, isLoading: false, isError: false }),
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

function renderCreateForm(onSubmit = vi.fn()) {
  render(<AccountForm account={null} accounts={[]} onSubmit={onSubmit} onCancel={vi.fn()} />)
  return onSubmit
}

async function selectOption(label: string, option: string) {
  await userEvent.click(screen.getByLabelText(label))
  await userEvent.click(screen.getByRole('button', { name: option }))
}

async function advanceCreateFormToDetails() {
  const cardNumber = screen.getByLabelText('Card number')
  fireEvent.change(cardNumber, { target: { value: '•••• •••• •••• 1234' } })
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
  await screen.findByLabelText('Account name')
}

describe('AccountForm currency precision', () => {
  it('groups the opening balance and shows its currency code inside the field', async () => {
    renderCreateForm()
    await advanceCreateFormToDetails()

    const openingBalance = screen.getByLabelText('Balance')
    await userEvent.type(openingBalance, '1234567.89')

    expect(openingBalance).toHaveValue('1,234,567.89')
    expect(openingBalance.parentElement).toHaveTextContent('HKD')
  })

  it('uses the JPY quantum and rejects a fractional opening balance', async () => {
    const onSubmit = renderCreateForm()
    await selectOption('Currency', 'JPY')
    await advanceCreateFormToDetails()
    await userEvent.type(screen.getByLabelText('Account name'), 'JPY cash')

    const openingBalance = screen.getByLabelText('Balance')
    expect(openingBalance).toHaveAttribute('step', '1')
    await userEvent.clear(openingBalance)
    await userEvent.type(openingBalance, '100.5')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))

    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Opening balance must use at most 0 decimal places for JPY.'
    )
  })

  it('preserves a valid CLF opening balance without rounding', async () => {
    const onSubmit = renderCreateForm()
    await selectOption('Currency', 'CLF')
    await advanceCreateFormToDetails()
    await userEvent.type(screen.getByLabelText('Account name'), 'CLF cash')

    const openingBalance = screen.getByLabelText('Balance')
    expect(openingBalance).toHaveAttribute('step', '0.0001')
    await userEvent.clear(openingBalance)
    await userEvent.type(openingBalance, '1.2345')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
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
      type: 'credit_card',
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
  it('renders the account roster as a grouped, full-column table', async () => {
    const account = {
      id: 'cash-1',
      name: 'Operating account',
      type: 'asset',
      currency_code: 'HKD',
      current_balance: 12500,
      current_balance_reporting: 12500,
      include_net_worth: true,
      notes: null,
      card_network: 'generic',
      card_last4: null,
      credit_card: null,
      last_activity_date: '2026-07-18',
    } as AccountResponse

    render(
      <MemoryRouter>
        <AccountsRoster accounts={[account]} reportingCurrency="HKD" />
      </MemoryRouter>
    )

    const table = screen.getByRole('table', { name: 'Accounts table' })
    expect(table.querySelector('thead')).toHaveClass('[&_tr]:border-b-0')
    expect(within(table).getByRole('columnheader', { name: 'Account' })).toBeInTheDocument()
    expect(within(table).getByRole('columnheader', { name: 'Last activity' })).toBeInTheDocument()
    expect(within(table).getByRole('columnheader', { name: 'Currency' })).toBeInTheDocument()
    expect(within(table).getByRole('columnheader', { name: 'Balance' })).toBeInTheDocument()
    expect(within(table).getByRole('columnheader', { name: 'Limit' })).toBeInTheDocument()
    expect(within(table).getByText('Assets')).toBeInTheDocument()
    expect(within(table).queryByRole('columnheader', { name: 'Net worth' })).not.toBeInTheDocument()
    expect(within(table).getByText('18 Jul 2026')).toBeInTheDocument()
    expect(within(table).queryByText('Checking')).not.toBeInTheDocument()
    expect(table.querySelector('[data-currency-flag]')).toHaveAttribute(
      'data-currency-flag-variant',
      'small'
    )
    const accountLink = within(table).getByRole('link', { name: 'Open Operating account' })
    expect(accountLink).toHaveAttribute('href', '/accounts/cash-1')
    const assetsToggle = within(table).getByRole('button', { name: 'Assets accounts' })
    expect(assetsToggle).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(assetsToggle)
    expect(
      within(table).queryByRole('link', { name: 'Open Operating account' })
    ).not.toBeInTheDocument()
    expect(assetsToggle).toHaveAttribute('aria-expanded', 'false')
  })

  it('shows credit-card exposure and limit with source-currency MoneyParts', () => {
    const account = {
      id: 'card-1',
      name: 'Kuwait card',
      type: 'credit_card',
      currency_code: 'KWD',
      current_balance: -250.125,
      current_balance_reporting: -250.125,
      include_net_worth: true,
      notes: null,
      card_network: 'visa',
      card_last4: '1234',
      credit_card: {
        credit_limit: 1000.123,
        total_exposure_amount: 250.125,
      },
      last_activity_date: null,
    } as AccountResponse

    render(
      <MemoryRouter>
        <AccountsRoster accounts={[account]} reportingCurrency="KWD" />
      </MemoryRouter>
    )

    const row = screen.getByRole('link', { name: 'Open Kuwait card' }).closest('tr')
    expect(row).not.toBeNull()
    expect(within(row as HTMLTableRowElement).getByLabelText('250.125 KWD')).toBeInTheDocument()
    expect(within(row as HTMLTableRowElement).getByLabelText('1,000.123 KWD')).toBeInTheDocument()
    expect(within(row as HTMLTableRowElement).getByText('/')).toBeInTheDocument()
  })

  it('shows account balances with the source and reporting currencies minor units', () => {
    const account = {
      id: 'clf-1',
      name: 'CLF account',
      type: 'asset',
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
        totalLiabilities={0.456}
        totalAssets={1.69}
        accountCount={4}
        assetAccountCount={3}
        liabilityAccountCount={1}
        momChange={null}
      />
    )

    expect(screen.getByLabelText('1.234 KWD')).toBeInTheDocument()
    expect(screen.getByLabelText('0.123 KWD')).toBeInTheDocument()
    expect(screen.getByLabelText('0.456 KWD')).toBeInTheDocument()
    expect(screen.getByText('Liabilities')).toBeInTheDocument()
    expect(screen.getByText('Accounts')).toBeInTheDocument()
    expect(screen.getByText('4')).toBeInTheDocument()
    expect(screen.getByText('3 assets · 1 liability')).toBeInTheDocument()
  })
})
