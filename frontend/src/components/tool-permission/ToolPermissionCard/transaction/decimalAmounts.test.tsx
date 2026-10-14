import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import type { ProposalGroupView } from '../../proposals/types'
import { ToolPermissionCard, ToolPermissionCardLookupDataProvider } from '../index'
import { amountNumber, formatCellValue } from '../shared/formatters'

afterEach(cleanup)

describe('Proposal decimal amounts', () => {
  it('renders the four amounts from the reported HSBC screenshot and their total', () => {
    // Transcribed from the user-provided acceptance image; no ledger seed or writes.
    const rows = [
      ['Uber', '34.49'],
      ['YAKINIKU LIKE', '187.00'],
      ["McDonald's", '48.50'],
      ['Order.Place', '110.00'],
    ]
    const group: ProposalGroupView = {
      group_id: 'screenshot',
      kind: 'transaction_batch',
      status: 'pending',
      title: 'Proposal',
      summary: '',
      version: 1,
      items: rows.map(([description, amount], index) => ({
        item_id: String(index),
        display_order: index,
        action_type: 'create_transaction',
        status: 'pending',
        execution_result: null,
        current_revision: {
          revision_id: String(index),
          summary: description,
          status: 'pending',
          details: {},
          impact_snapshot: {},
          payload: {
            description,
            amount,
            currency: 'HKD',
            type: 'expense',
            date: index === 0 ? '2026-10-12' : '2026-10-11',
            tags: ['Daily Expenses'],
          },
        },
      })),
    }
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ToolPermissionCardLookupDataProvider
          value={{
            timezone: 'Asia/Hong_Kong',
            categories: [],
            accountsData: { source_accounts: [], destination_accounts: [] },
            businessTagsData: { tags: [], total_transactions_with_business_tag: 0 },
          }}
        >
          <ToolPermissionCard proposalGroup={group} messageId={1} canAct={false} />
        </ToolPermissionCardLookupDataProvider>
      </QueryClientProvider>
    )
    for (const [description, amount] of rows) {
      expect(screen.getByText(description)).toBeInTheDocument()
      expect(screen.getByLabelText(`-${amount} HKD`)).toBeInTheDocument()
    }
    expect(screen.getByLabelText('379.99 HKD')).toBeInTheDocument()
  })

  it('keeps exact decimal digits and distinguishes zero from missing amounts', () => {
    expect(formatCellValue('amount', '9007199254740993.01')).toBe('9,007,199,254,740,993.01')
    expect(amountNumber('0')).toBe(0)
    expect(formatCellValue('amount', 34.49)).toBe('34.49')
    for (const value of [null, undefined, '', ' ', 'NaN', Number.POSITIVE_INFINITY]) {
      expect(amountNumber(value)).toBeNull()
    }
  })
})
