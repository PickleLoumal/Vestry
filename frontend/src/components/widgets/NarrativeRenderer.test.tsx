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

  it('renders ledger expense hovercard value and source meta from backend metadata', () => {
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
    expect(within(tooltip).queryByText('Fact')).not.toBeInTheDocument()
    expect(within(tooltip).getByText('Description')).toBeInTheDocument()
    expect(within(tooltip).getByText('Office lobby coffee')).toBeInTheDocument()
    expect(within(tooltip).getByText('Account')).toBeInTheDocument()
    expect(within(tooltip).getByText('HSBC Pulse HKD')).toBeInTheDocument()
    expect(within(tooltip).getByText('Date')).toBeInTheDocument()
    expect(within(tooltip).getByText('2026-06-05')).toBeInTheDocument()
    expect(within(tooltip).getByText('Captured').parentElement?.parentElement).toHaveClass('hidden')
    expect(within(tooltip).getByText('Recorded expense amount')).toBeInTheDocument()
    expect(within(tooltip).getByText('Transaction amount')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Dataset')).not.toBeInTheDocument()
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

  it('renders recent spending summary facts separately from transaction facts', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Recent spending total (HKD)',
          display_value: 'HKD 248.00',
          calculation_method: 'Sum of read-only expense transactions in the requested period',
          field_path: 'currency_totals.0.amount',
          tool_name: 'ledger_recent_spending_read',
          api_endpoint: 'GET /transactions/recent-spending',
          group: 'recent_spending_summary',
          metadata: {
            metric_type: 'recent_spending_total',
            currency: 'HKD',
            transaction_count: 7,
            period_mode: 'this_week',
            period_start_date: '2026-06-08',
            period_end_date: '2026-06-10',
            match_query: 'coffee',
          },
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'HKD 248.00' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Spending total')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Transaction')).not.toBeInTheDocument()
    expect(within(tooltip).getByText('Transactions')).toBeInTheDocument()
    expect(within(tooltip).getByText('7')).toBeInTheDocument()
    expect(within(tooltip).getByText('Currency')).toBeInTheDocument()
    expect(within(tooltip).getByText('HKD')).toBeInTheDocument()
    expect(within(tooltip).getByText('Period')).toBeInTheDocument()
    expect(within(tooltip).getByText('2026-06-08 to 2026-06-10')).toBeInTheDocument()
    expect(within(tooltip).getByText('Query')).toBeInTheDocument()
    expect(within(tooltip).getByText('coffee')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Recent spending total (HKD)')).not.toBeInTheDocument()
  })

  it('renders verification status in the hovercard header without a meta-row label', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={buildFact()}
        verification={{
          fact_id: 'fact_0001',
          label: 'Runway',
          source: 'quant',
          display_value: 'USD 100',
          numeric_value: 100,
          unit: 'USD',
          match_type: 'exact',
          confidence: 1,
          tooltip: 'Matched exactly.',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'USD 100' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('100%')).toBeInTheDocument()
    expect(within(tooltip).getByLabelText('100% exact')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Verification')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('Source')).not.toBeInTheDocument()
  })

  it('renders monthly expense hovercard title and meta from backend metadata', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Monthly Expense: 2026-04 (Groceries)',
          display_value: '2,276.23 HKD',
          field_path: 'expense_breakdown.trend.1.amount',
          tool_name: 'quant_get_expenses',
          api_endpoint: 'ledger_sql/get_expenses_by_period',
          metadata: {
            metric_type: 'monthly_expense',
            period: '2026-04',
            category: 'Groceries',
          },
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: '2,276.23 HKD' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Monthly expense')).toBeInTheDocument()
    expect(within(tooltip).getAllByText('Groceries')).toHaveLength(2)
    expect(within(tooltip).getByText('Period')).toBeInTheDocument()
    expect(within(tooltip).getByText('2026-04')).toBeInTheDocument()
    expect(within(tooltip).getByText('Category')).toBeInTheDocument()
    expect(within(tooltip).getByText('Monthly expense amount')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Dataset')).not.toBeInTheDocument()
    expect(within(tooltip).getByText('Expense breakdown lookup')).toBeInTheDocument()
    expect(
      within(tooltip).queryByText('Monthly Expense: 2026-04 (Groceries)')
    ).not.toBeInTheDocument()
  })

  it('does not infer monthly expense metadata from legacy labels', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Monthly Expense: 2026-04 (Groceries)',
          display_value: '2,276.23 HKD',
          field_path: 'expense_breakdown.trend.1.amount',
          group: 'expense_trend',
          tool_name: 'quant_get_expenses',
          api_endpoint: 'ledger_sql/get_expenses_by_period',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: '2,276.23 HKD' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Monthly expense')).toBeInTheDocument()
    expect(
      within(tooltip).queryByText('Monthly Expense: 2026-04 (Groceries)')
    ).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('Period')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('2026-04')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('Category')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('Groceries')).not.toBeInTheDocument()
  })

  it('keeps the hovercard inside the viewport near screen edges', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    const originalInnerWidth = window.innerWidth
    const originalInnerHeight = window.innerHeight
    const widthDescriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetWidth')
    const heightDescriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight')
    Object.defineProperty(HTMLElement.prototype, 'offsetWidth', {
      configurable: true,
      get: () => 256,
    })
    Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
      configurable: true,
      get: () => 260,
    })
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 800 })
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 300 })

    try {
      render(
        <FactSpan
          fact={{
            ...buildFact(),
            label: 'Weekend brunch expense (2026-06-06)',
            display_value: 'HKD 318.00',
            tool_name: 'ledger_recent_spending_read',
            api_endpoint: 'GET /transactions/recent-spending',
            metadata: {
              transaction_description: 'Weekend brunch',
              transaction_type: 'expense',
            },
          }}
        />
      )

      const trigger = screen.getByRole('button', { name: 'HKD 318.00' })
      vi.spyOn(trigger, 'getBoundingClientRect').mockReturnValue({
        x: 760,
        y: 250,
        top: 250,
        right: 790,
        bottom: 270,
        left: 760,
        width: 30,
        height: 20,
        toJSON: () => ({}),
      } as DOMRect)

      fireEvent.mouseEnter(trigger)
      act(() => vi.advanceTimersByTime(250))

      const tooltip = screen.getByRole('tooltip')
      expect(tooltip).toHaveStyle({ left: '532px', top: '12px' })
      expect(Number.parseFloat(tooltip.style.left)).toBeLessThanOrEqual(800 - 12 - 256)
      expect(Number.parseFloat(tooltip.style.top)).toBeGreaterThanOrEqual(12)
    } finally {
      if (widthDescriptor) {
        Object.defineProperty(HTMLElement.prototype, 'offsetWidth', widthDescriptor)
      }
      if (heightDescriptor) {
        Object.defineProperty(HTMLElement.prototype, 'offsetHeight', heightDescriptor)
      }
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalInnerWidth })
      Object.defineProperty(window, 'innerHeight', {
        configurable: true,
        value: originalInnerHeight,
      })
    }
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
