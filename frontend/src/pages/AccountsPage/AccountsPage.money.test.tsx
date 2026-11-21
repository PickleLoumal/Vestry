import type { AccountResponse } from '@/shared/api'
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AccountsRoster } from '@/components/accounts/AccountsRoster'
import { AccountsSummaryKpiRow } from '@/components/accounts/AccountsSummaryKpiRow'

import { AccountForm } from './index'

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD', ledger: null, isLoading: false, isError: false }),
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

beforeEach(() => {
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
  )
})
afterEach(() => vi.unstubAllGlobals())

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
      },
    } as AccountResponse

    render(<AccountForm account={account} accounts={[]} onSubmit={vi.fn()} onCancel={vi.fn()} />)

    expect(screen.getByLabelText('Credit limit')).toHaveAttribute('step', '0.001')
    expect(screen.queryByLabelText('Autopay')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Minimum payment rule')).not.toBeInTheDocument()
  })
})

describe('AccountsPage currency display', () => {
  it('renders real accounts in the source holdings surface without legacy group bars', () => {
    const lastActivityAt = new Date(Date.now() - 40 * 24 * 60 * 60 * 1000).toISOString()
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
      last_activity_date: lastActivityAt,
    } as AccountResponse

    render(
      <MemoryRouter>
        <AccountsRoster accounts={[account]} reportingCurrency="HKD" />
      </MemoryRouter>
    )

    const table = screen.getByRole('table', { name: 'Accounts table' })
    expect(table).toHaveClass('vestry-holdings-table')
    expect(table.parentElement).toHaveClass('vestry-holdings-scroll', 'scrollbar-hide')
    expect(table.querySelectorAll('col')).toHaveLength(8)
    expect(within(table).getByRole('columnheader', { name: 'Account' })).toHaveAttribute(
      'aria-sort',
      'none'
    )
    expect(within(table).getByRole('columnheader', { name: 'Last activity' })).toHaveAttribute(
      'aria-sort',
      'none'
    )
    expect(within(table).getByRole('button', { name: 'Sort by Account' })).toBeInTheDocument()
    expect(within(table).getByRole('button', { name: 'Sort by Last activity' })).toBeInTheDocument()
    expect(within(table).getByRole('button', { name: 'Sort by Currency' })).toBeInTheDocument()
    expect(within(table).getByRole('button', { name: 'Sort by Balance' })).toBeInTheDocument()
    expect(within(table).getByRole('button', { name: 'Sort by Utilization' })).toBeInTheDocument()
    expect(
      within(table)
        .getAllByRole('columnheader')
        .map((cell) => cell.textContent)
    ).toEqual([
      'Account name',
      'Account',
      'Currency',
      'Utilization',
      'Last activity',
      "Today's change",
      'Balance',
      'All-time change',
    ])
    expect(within(table).getByText('Assets')).toBeInTheDocument()
    expect(within(table).queryByRole('columnheader', { name: 'Net worth' })).not.toBeInTheDocument()
    const lastActivity = within(table).getByText(lastActivityAt.slice(0, 10))
    expect(lastActivity).toBeInTheDocument()
    expect(lastActivity.closest('td')).toHaveClass('vestry-holdings-muted')
    expect(lastActivity.closest('td')).not.toHaveClass('text-[12px]')
    expect(within(table).queryByText('Checking')).not.toBeInTheDocument()
    expect(table.querySelector('[data-currency-flag]')).toBeNull()
    const accountLink = within(table).getByRole('link', { name: 'Open Operating account' })
    expect(accountLink).toHaveAttribute('href', '/accounts/cash-1')
    const accountRow = accountLink.closest('tr')
    expect(accountRow).not.toBeNull()
    expect(accountRow).toHaveClass('vestry-holdings-row')
    expect(accountRow).not.toHaveClass('border-zinc-100')
    expect(accountRow?.querySelectorAll('td')).toHaveLength(8)
    for (const cell of accountRow?.querySelectorAll('td') ?? []) {
      expect(cell).not.toHaveClass('py-2')
      expect(cell).not.toHaveClass('py-3.5')
    }
    expect(within(table).getByText('Assets')).toHaveClass('vestry-holdings-account')
    expect(within(table).queryByRole('button', { name: 'Assets accounts' })).toBeNull()
  })

  it('shows canonical utilization and source-currency balance without the old limit column', () => {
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
        utilization_pct: 25.01,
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
    expect(within(row as HTMLTableRowElement).getByLabelText('-250.125 KWD')).toBeInTheDocument()
    expect(within(row as HTMLTableRowElement).getByText('25.01%')).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Limit' })).toBeNull()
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

    expect(screen.getByTitle('10.123 KWD')).toBeInTheDocument()
    expect(screen.getByLabelText('1.2345 CLF')).toBeInTheDocument()
  })

  it('keeps individual balances without the superseded group subtotal row', () => {
    const accounts = [
      {
        id: 'cash-1',
        name: 'Cash one',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 80,
        current_balance_reporting: 80,
        include_net_worth: true,
        card_network: 'generic',
      },
      {
        id: 'cash-2',
        name: 'Cash two',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 220.25,
        current_balance_reporting: 220.25,
        include_net_worth: true,
        card_network: 'generic',
      },
    ] as AccountResponse[]

    render(
      <MemoryRouter>
        <AccountsRoster accounts={accounts} reportingCurrency="HKD" />
      </MemoryRouter>
    )

    expect(screen.queryByRole('button', { name: 'Assets accounts' })).toBeNull()
    expect(screen.getByLabelText('80.00 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('220.25 HKD')).toBeInTheDocument()
  })

  it('sorts account fields and cycles back to the original input order', async () => {
    const now = Date.now()
    const accounts = [
      {
        id: 'card-a',
        name: 'Alpha card',
        type: 'credit_card',
        currency_code: 'CNY',
        current_balance: -30,
        current_balance_reporting: 300,
        include_net_worth: true,
        card_network: 'generic',
        last_activity_date: new Date(now - 24 * 60 * 60 * 1000).toISOString(),
        credit_card: { credit_limit: 900, utilization_pct: 90 },
      },
      {
        id: 'card-b',
        name: 'Bravo card',
        type: 'credit_card',
        currency_code: 'HKD',
        current_balance: -10,
        current_balance_reporting: 100,
        include_net_worth: true,
        card_network: 'generic',
        last_activity_date: new Date(now - 3 * 24 * 60 * 60 * 1000).toISOString(),
        credit_card: { credit_limit: 500, utilization_pct: 50 },
      },
      {
        id: 'card-c',
        name: 'Charlie card',
        type: 'credit_card',
        currency_code: 'USD',
        current_balance: -20,
        current_balance_reporting: 200,
        include_net_worth: true,
        card_network: 'generic',
        last_activity_date: null,
        credit_card: { credit_limit: 700, utilization_pct: 70 },
      },
    ] as AccountResponse[]

    render(
      <MemoryRouter>
        <AccountsRoster accounts={accounts} reportingCurrency="HKD" />
      </MemoryRouter>
    )

    const accountOrder = () =>
      screen
        .getAllByRole('link', { name: /^Open / })
        .map((link) => link.getAttribute('aria-label')?.replace('Open ', ''))

    expect(accountOrder()).toEqual(['Alpha card', 'Bravo card', 'Charlie card'])

    await userEvent.click(screen.getByRole('button', { name: 'Sort by Account name' }))
    expect(accountOrder()).toEqual(['Alpha card', 'Bravo card', 'Charlie card'])
    await userEvent.click(screen.getByRole('button', { name: 'Sort by Account name' }))
    expect(accountOrder()).toEqual(['Charlie card', 'Bravo card', 'Alpha card'])

    await userEvent.click(screen.getByRole('button', { name: 'Sort by Last activity' }))
    expect(accountOrder()).toEqual(['Bravo card', 'Alpha card', 'Charlie card'])

    await userEvent.click(screen.getByRole('button', { name: 'Sort by Currency' }))
    expect(accountOrder()).toEqual(['Alpha card', 'Bravo card', 'Charlie card'])

    await userEvent.click(screen.getByRole('button', { name: 'Sort by Balance' }))
    expect(accountOrder()).toEqual(['Alpha card', 'Charlie card', 'Bravo card'])

    await userEvent.click(screen.getByRole('button', { name: 'Sort by Utilization' }))
    expect(accountOrder()).toEqual(['Bravo card', 'Charlie card', 'Alpha card'])
    expect(screen.getByRole('columnheader', { name: 'Utilization' })).toHaveAttribute(
      'aria-sort',
      'ascending'
    )

    await userEvent.click(screen.getByRole('button', { name: 'Sort by Utilization' }))
    expect(accountOrder()).toEqual(['Alpha card', 'Charlie card', 'Bravo card'])
    expect(screen.getByRole('columnheader', { name: 'Utilization' })).toHaveAttribute(
      'aria-sort',
      'descending'
    )
    await userEvent.click(screen.getByRole('button', { name: 'Sort by Utilization' }))
    expect(accountOrder()).toEqual(['Alpha card', 'Bravo card', 'Charlie card'])
    expect(screen.getByRole('columnheader', { name: 'Utilization' })).toHaveAttribute(
      'aria-sort',
      'none'
    )
  })

  it.each([false, true])('uses reporting-currency precision for API amounts (string=%s)', (decimalStrings) => {
    const amount = (value: number) => decimalStrings ? String(value) : value
    render(
      <AccountsSummaryKpiRow
        reportingCurrency="KWD"
        netWorth={amount(1.234)}
        liquidAssets={amount(0.123)}
        totalLiabilities={amount(0.456)}
        totalAssets={amount(1.69)}
        accountCount={4}
        assetAccountCount={3}
        liabilityAccountCount={1}
        periodChange={null}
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
