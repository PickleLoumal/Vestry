import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { TransactionTableRow } from './index'

describe('TransactionTableRow', () => {
  it('shows both sent and received amounts for a cross-currency transfer', () => {
    render(
      <table>
        <tbody>
          <TransactionTableRow
            transaction={{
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
              executed_fx_rate: 0.9227319149,
              reference_fx_rate: 0.93,
              reference_fx_rate_source: 'fx_rates',
              fx_gain_loss_amount: -17.08,
              fx_gain_loss_currency: 'CNY',
              description: '转账至工商银行',
              date: '2026-07-13',
              source_account: 'HSBC Mastercard',
              source_account_id: 'source-account',
              destination_account: '工商银行',
              destination_account_id: 'destination-account',
              tags: [],
            }}
          />
        </tbody>
      </table>
    )

    expect(screen.getByText('Sent')).toBeInTheDocument()
    expect(screen.getByLabelText('2,350.00 HKD')).toBeInTheDocument()
    expect(screen.getByText('Received')).toBeInTheDocument()
    expect(screen.getByLabelText('2,168.42 CNY')).toBeInTheDocument()
    expect(screen.getByText(/FX loss/)).toBeInTheDocument()
    expect(screen.getByLabelText('17.08 CNY')).toBeInTheDocument()
    expect(screen.getByText('Jul 13')).toBeInTheDocument()
    expect(screen.getByText('HSBC Mastercard → 工商银行')).toBeInTheDocument()
    expect(screen.getByRole('row')).toHaveClass('border-zinc-100')
  })
})
