import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { AccountTransactionQueue } from './AccountTransactionQueue'
import type { TransactionResponse } from './types'

function QueueHarness({
  transactions,
  onActivate,
}: {
  transactions: TransactionResponse[]
  onActivate: (transaction: TransactionResponse) => void
}) {
  const buttonRefs = useRef(new Map<string, HTMLButtonElement>())
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set())
  return (
    <AccountTransactionQueue
      transactions={transactions}
      activeTransactionId={transactions[0]?.id ?? null}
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
          if (allSelected) return new Set()
          return new Set(ids)
        })
      }}
      buttonRefs={buttonRefs}
    />
  )
}

describe('AccountTransactionQueue', () => {
  it('renders CSV-style columns, multi-select, and activates a row on click', async () => {
    const user = userEvent.setup()
    const onActivate = vi.fn()
    render(
      <QueueHarness
        onActivate={onActivate}
        transactions={[
          {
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
          },
        ]}
      />
    )

    expect(screen.getByRole('columnheader', { name: /Date/i })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Transaction' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Account' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Category' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Amount' })).toBeInTheDocument()
    expect(screen.getByText('May 27')).toBeInTheDocument()
    expect(screen.getByText('Xbox Game Pass')).toBeInTheDocument()
    expect(screen.getByText('休闲玩乐')).toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: 'Select transaction: Xbox Game Pass' }))
    expect(
      screen.getByRole('checkbox', { name: 'Select transaction: Xbox Game Pass' })
    ).toBeChecked()

    expect(screen.getByLabelText('Select all visible transactions')).toHaveClass('-left-5')
    expect(screen.getByLabelText('Select transaction: Xbox Game Pass')).toHaveClass('-left-5')
    expect(
      document.querySelector('[data-account-transaction-queue-row-background]')
    ).toHaveClass('-left-8', '-right-6')
    expect(document.querySelector('[data-account-transaction-queue]')).not.toHaveClass('pl-10')

    await user.click(screen.getByRole('button', { name: 'Review transaction: Xbox Game Pass' }))
    expect(onActivate).toHaveBeenCalledWith(expect.objectContaining({ id: 'tx-1' }))
  })

  it('shows sent and received amounts for cross-currency transfers', () => {
    const buttonRefs = { current: new Map<string, HTMLButtonElement>() }
    render(
      <AccountTransactionQueue
        activeTransactionId={null}
        selectedIds={new Set()}
        buttonRefs={buttonRefs}
        onActivate={vi.fn()}
        onToggleSelect={vi.fn()}
        onToggleSelectAll={vi.fn()}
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
  })
})
