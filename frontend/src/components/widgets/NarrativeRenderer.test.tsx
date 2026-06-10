import { act, fireEvent, render, screen, within } from '@testing-library/react'
import type { ComponentType } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import * as widgets from './index'

const buildFact = () => ({
  id: 'fact_0001',
  source: 'quant' as const,
  kind: 'metric' as const,
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-23T00:00:00Z',
  fact_scope: 'user_financial' as const,
})

const buildParts = () => [
  { type: 'text' as const, text: 'Your runway is ' },
  { type: 'ref' as const, fact_id: 'fact_0001' },
  { type: 'text' as const, text: ' after this purchase.' },
]

afterEach(() => {
  vi.useRealTimers()
})

describe('Analysis widgets', () => {
  it('renders FactSpan using display_value and preserves fact_id', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan

    expect(FactSpan).toBeTypeOf('function')

    const handleSelect = vi.fn()

    render(<FactSpan fact={buildFact()} onSelect={handleSelect} />)

    const factButton = screen.getByRole('button', { name: 'USD 100' })
    expect(factButton).toHaveAttribute('data-fact-id', 'fact_0001')

    fireEvent.click(factButton)

    expect(handleSelect).toHaveBeenCalledWith('fact_0001')
  })

  it('renders ledger expense hovercard title, subtitle, and source meta from backend metadata', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Office lobby coffee expense (2026-06-05)',
          display_value: 'HKD 25.00',
          calculation_method: 'Ledger expense transaction amount',
          field_path: 'items.10.amount',
          tool_name: 'ledger_recent_spending_read',
          api_endpoint: 'GET /transactions/recent-spending',
          metadata: {
            account_name: 'HSBC Pulse HKD',
            transaction_description: 'Office lobby coffee',
            transaction_type: 'expense',
            transaction_date: '2026-06-05',
          },
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'HKD 25.00' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Expense')).toBeInTheDocument()
    expect(within(tooltip).getByText('Office lobby coffee')).toBeInTheDocument()
    expect(within(tooltip).getByText('Account')).toBeInTheDocument()
    expect(within(tooltip).getByText('HSBC Pulse HKD')).toBeInTheDocument()
    expect(within(tooltip).getByText('Date')).toBeInTheDocument()
    expect(within(tooltip).getByText('2026-06-05')).toBeInTheDocument()
    expect(within(tooltip).getByText('Recorded expense amount')).toBeInTheDocument()
    expect(within(tooltip).getByText('Transaction amount')).toBeInTheDocument()
    expect(within(tooltip).getByText('Recent spending lookup')).toBeInTheDocument()
    expect(
      within(tooltip).queryByText('Office lobby coffee expense (2026-06-05)')
    ).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('items / 10 / amount')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('Ledger Recent Spending Read')).not.toBeInTheDocument()
  })

  it('does not infer transaction date or subtitle from the ledger fact label', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Office lobby coffee expense (2026-06-05)',
          display_value: 'HKD 25.00',
          tool_name: 'ledger_recent_spending_read',
          api_endpoint: 'GET /transactions/recent-spending',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'HKD 25.00' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Transaction')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Office lobby coffee')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('Date')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('2026-06-05')).not.toBeInTheDocument()
  })

  it('renders flat analysis parts and maps ref parts to FactSpan', () => {
    const AnalysisRenderer = (
      widgets as { AnalysisRenderer?: ComponentType<Record<string, unknown>> }
    ).AnalysisRenderer

    expect(AnalysisRenderer).toBeTypeOf('function')

    const handleSelect = vi.fn()

    render(
      <AnalysisRenderer parts={buildParts()} facts={[buildFact()]} onFactSelect={handleSelect} />
    )

    expect(screen.getByText(/Your runway is/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'USD 100' })).toBeInTheDocument()
    expect(screen.getByText(/after this purchase\./)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'USD 100' }))

    expect(handleSelect).toHaveBeenCalledWith('fact_0001')
  })
})
