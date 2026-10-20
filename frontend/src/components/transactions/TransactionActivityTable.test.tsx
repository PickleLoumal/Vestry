import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { TransactionActivityTable } from './TransactionActivityTable'
import type { TransactionResponse } from './types'
import { DEFAULT_ICON_APPEARANCE, saveIconAppearance } from '@/components/icons/iconAppearance'

const EXPENSE_TRANSACTION: TransactionResponse = {
  id: 'tx-1',
  type: 'expense',
  amount: 299.03,
  currency: 'HKD',
  amount_base: 299.03,
  reporting_currency: 'HKD',
  description: 'Xbox Game Pass',
  date: '2026-05-27',
  source_account: '汇财金卡(7486)',
  source_account_id: 'acc-1',
  destination_account: '',
  destination_account_id: '',
  category_name: '休闲玩乐',
  tags: [],
}

it('uses current category color and icon instead of the transaction snapshot', () => {
  saveIconAppearance({ defaults: { ...DEFAULT_ICON_APPEARANCE, mode: 'monochrome' }, overrides: {} })
  try {
    const { container } = render(<TransactionActivityTable
      transactions={[{ ...EXPENSE_TRANSACTION, category_id: 'current-category', category_icon_key: 'vestry:food' }]}
      categories={[{ id: 'current-category', color: '#123456', icon_key: 'vestry:travel' }]}
      showCategory
    />)
    const icon = container.querySelector<SVGElement>('[data-transaction-category-pill] svg')
    expect(icon).toHaveAttribute('data-vestry-icon', 'travel')
    expect(icon?.style.color).toBe('rgb(18, 52, 86)')
  } finally {
    act(() => saveIconAppearance({ defaults: null, overrides: {} }))
  }
})

function ActivityHarness({
  onActivate,
}: { onActivate: (transaction: TransactionResponse) => void }) {
  const buttonRefs = useRef(new Map<string, HTMLButtonElement>())
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set())

  return (
    <TransactionActivityTable
      transactions={[EXPENSE_TRANSACTION]}
      activeTransactionId={EXPENSE_TRANSACTION.id}
      selectedIds={selectedIds}
      onActivate={onActivate}
      onToggleSelect={(id) => {
        setSelectedIds((current) => {
          const next = new Set(current)
          if (next.has(id)) next.delete(id)
          else next.add(id)
          return next
        })
      }}
      onToggleSelectAll={(ids) => {
        setSelectedIds((current) => {
          const allSelected = ids.length > 0 && ids.every((id) => current.has(id))
          return allSelected ? new Set() : new Set(ids)
        })
      }}
      buttonRefs={buttonRefs}
      edgeBleed
    />
  )
}

describe('TransactionActivityTable', () => {
  it('keeps selection in its own cell and shows the account-native balance', async () => {
    const onSelect = vi.fn()
    const onActivate = vi.fn()
    render(
      <TransactionActivityTable
        appearance="data-table"
        showBalance
        transactions={[
          {
            ...EXPENSE_TRANSACTION,
            account_balance_after: 1234.56,
            account_balance_currency: 'HKD',
          },
        ]}
        onActivate={onActivate}
        onToggleSelect={onSelect}
        onToggleSelectAll={vi.fn()}
      />
    )
    const checkbox = screen.getByRole('checkbox', { name: 'Select transaction: Xbox Game Pass' })
    expect(checkbox.closest('td')).not.toBe(screen.getByText('May 27').closest('td'))
    expect(screen.getByRole('columnheader', { name: 'Balance after' })).toBeInTheDocument()
    expect(screen.getByLabelText('1,234.56 HKD')).toBeInTheDocument()
    await userEvent.click(checkbox)
    expect(onSelect).toHaveBeenCalledWith('tx-1')
    expect(onActivate).not.toHaveBeenCalled()
  })

  it('keeps history headers through loading and empty results, then opens a transaction', async () => {
    const onActivate = vi.fn()
    const user = userEvent.setup()
    const props = {
      appearance: 'data-table' as const,
      onActivate,
      emptyMessage: 'No transactions found for this account.',
    }
    const view = render(<TransactionActivityTable {...props} transactions={[]} loading />)
    expect(screen.getAllByRole('columnheader')).toHaveLength(5)
    expect(screen.queryByText(props.emptyMessage)).not.toBeInTheDocument()

    view.rerender(<TransactionActivityTable {...props} transactions={[]} />)
    const table = screen.getByRole('table')
    expect(within(table).getAllByRole('columnheader')).toHaveLength(5)
    expect(within(table).getByText(props.emptyMessage)).toBeInTheDocument()

    view.rerender(<TransactionActivityTable {...props} transactions={[EXPENSE_TRANSACTION]} />)
    await user.click(screen.getByRole('button', { name: 'Review transaction: Xbox Game Pass' }))
    expect(onActivate).toHaveBeenCalledWith(EXPENSE_TRANSACTION)
  })

  it('renders the header and activity rows as one formal table', async () => {
    const user = userEvent.setup()
    const onActivate = vi.fn()
    render(<ActivityHarness onActivate={onActivate} />)

    const table = screen.getByRole('table', { name: 'Transaction activity' })
    const headers = within(table).getAllByRole('columnheader')
    const row = within(table).getByText('Xbox Game Pass').closest('tr')

    expect(table.tagName).toBe('TABLE')
    expect(headers.map((header) => header.textContent?.trim())).toEqual([
      'Date',
      'Transaction',
      'Account',
      'Category',
      'Amount',
    ])
    const headerGroup = headers[0]?.closest('thead')
    expect(headers.every((header) => header.closest('thead') === headerGroup)).toBe(true)
    expect(headerGroup).toHaveClass('bg-background')
    expect(headerGroup).not.toHaveClass('sticky')
    expect(headers.every((header) => !header.classList.contains('sticky'))).toBe(true)
    expect(headers.every((header) => header.classList.contains('bg-background'))).toBe(true)
    expect(headers.every((header) => header.classList.contains('text-xs'))).toBe(true)
    expect(table.rows[0]).toBe(headerGroup?.rows[0])
    expect(table.rows[1]).toBe(row)
    expect(table.parentElement).not.toHaveClass('overflow-auto')
    expect(row?.closest('tbody')).not.toBeNull()
    expect(row).toHaveClass('border-border-soft')
    expect(row).toHaveClass('[&>td:first-child]:before:w-8')
    expect(row).toHaveClass('[&>td:last-child]:after:w-6')
    expect(row).toHaveClass('hover:[&>td:first-child]:before:rounded-l-[10px]')
    expect(row).toHaveClass('hover:[&>td:last-child]:after:rounded-r-[10px]')
    expect(screen.getByText('May 27')).toBeInTheDocument()
    expect(screen.getByText('休闲玩乐')).toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: 'Select transaction: Xbox Game Pass' }))
    expect(
      screen.getByRole('checkbox', { name: 'Select transaction: Xbox Game Pass' })
    ).toBeChecked()

    await user.click(screen.getByRole('button', { name: 'Review transaction: Xbox Game Pass' }))
    expect(onActivate).toHaveBeenCalledWith(expect.objectContaining({ id: 'tx-1' }))
  })

  it('shows sent and received amounts for cross-currency transfers', () => {
    render(
      <TransactionActivityTable
        transactions={[
          {
            id: 'fx-transfer',
            type: 'transfer',
            amount: 2350,
            currency: 'HKD',
            amount_base: 2350,
            reporting_currency: 'HKD',
            original_amount: 2350,
            original_currency: 'HKD',
            settled_amount: 2168.42,
            settled_currency: 'CNY',
            description: '转账至工商银行',
            date: '2026-07-13',
            source_account: 'HSBC Mastercard',
            source_account_id: 'source-account',
            destination_account: '工商银行',
            destination_account_id: 'destination-account',
            tags: [],
          },
        ]}
      />
    )

    expect(screen.getByText('Sent')).toBeInTheDocument()
    expect(screen.getByLabelText('2,350.00 HKD')).toBeInTheDocument()
    expect(screen.getByText('Received')).toBeInTheDocument()
    expect(screen.getByLabelText('2,168.42 CNY')).toBeInTheDocument()
    expect(screen.getByText('–')).toBeInTheDocument()
  })

  it('renders Overview amounts in reporting currency', () => {
    render(
      <TransactionActivityTable
        transactions={[
          {
            ...EXPENSE_TRANSACTION,
            amount: 100,
            currency: 'USD',
            amount_base: 780,
            reporting_currency: 'HKD',
          },
        ]}
        amountBasis="reporting"
      />
    )

    expect(screen.getByLabelText('−780.00 HKD')).toBeInTheDocument()
    expect(screen.queryByLabelText('−100.00 USD')).not.toBeInTheDocument()
  })
})
