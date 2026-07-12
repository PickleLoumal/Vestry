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

  it('leaves FactSpan hovercards unscaled by default', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(<FactSpan fact={buildFact()} />)

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'USD 100' }))
    act(() => vi.advanceTimersByTime(250))

    expect(screen.getByRole('tooltip').style.transform).toBe('')
  })

  it('scales FactSpan hovercards when hoverScale is provided', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(<FactSpan fact={buildFact()} hoverScale={0.9} />)

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'USD 100' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(tooltip).toHaveStyle({ transform: 'scale(0.9)', transformOrigin: 'top left' })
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

  it('splits structured calculation metadata into separate hover rows', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Budget Avg: Shopping',
          display_value: '598.05 HKD',
          calculation_method:
            'period=last_3_complete_months; category_type=variable_observed; active_months=2; zero_months=1',
          field_path: 'budget_diagnostics.categories.average',
          raw_fields: ['Shopping'],
          tool_name: 'quant_get_budget_diagnostics',
          api_endpoint: 'ledger_sql/get_budget_category_diagnostics',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: '598.05 HKD' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Budget average')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Budget Avg: Shopping')).not.toBeInTheDocument()
    expect(within(tooltip).getByText('Meta')).toBeInTheDocument()
    expect(within(tooltip).getByText('Category')).toBeInTheDocument()
    expect(within(tooltip).getByText('Shopping')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Calculation')).not.toBeInTheDocument()
    expect(within(tooltip).getByText('Period')).toBeInTheDocument()
    expect(within(tooltip).getByText('last 3 complete months')).toBeInTheDocument()
    expect(within(tooltip).getByText('Category type')).toBeInTheDocument()
    expect(within(tooltip).getByText('variable observed')).toBeInTheDocument()
    expect(within(tooltip).getByText('Active months')).toBeInTheDocument()
    expect(within(tooltip).getByText('2')).toBeInTheDocument()
    expect(within(tooltip).getByText('Zero months')).toBeInTheDocument()
    expect(within(tooltip).getByText('1')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Field')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('Tool')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('quant_get_budget_diagnostics')).not.toBeInTheDocument()
    expect(
      within(tooltip).queryByText('ledger_sql/get_budget_category_diagnostics')
    ).not.toBeInTheDocument()
  })

  it('renders monthly budget facts with stable title and readable meta', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Budget Monthly: Shopping 2026-04',
          display_value: '1,152.14 HKD',
          field_path: 'budget_diagnostics.categories.3.monthly_amounts.2026-04',
          raw_fields: ['Shopping', '2026-04'],
          tool_name: 'quant_get_budget_diagnostics',
          api_endpoint: 'ledger_sql/get_budget_category_diagnostics',
          group: 'budget_category_monthly',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: '1,152.14 HKD' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Budget monthly amount')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Budget Monthly: Shopping 2026-04')).not.toBeInTheDocument()
    expect(within(tooltip).getByText('Amount')).toBeInTheDocument()
    expect(within(tooltip).getByLabelText('1,152.14 HKD')).toBeInTheDocument()
    expect(within(tooltip).getByText('Meta')).toBeInTheDocument()
    expect(within(tooltip).getByText('Category')).toBeInTheDocument()
    expect(within(tooltip).getByText('Shopping')).toBeInTheDocument()
    expect(within(tooltip).getByText('Month')).toBeInTheDocument()
    expect(within(tooltip).getByText('2026-04')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Field')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('Tool')).not.toBeInTheDocument()
  })

  it('renders budget distribution facts with the stable percentile title', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Budget P75: Utilities',
          display_value: '675.00 HKD',
          calculation_method:
            'period=last_3_complete_months; category_type=variable_observed; active_months=3; zero_months=0',
          field_path: 'budget_diagnostics.categories.4.p75',
          raw_fields: ['Utilities'],
          tool_name: 'quant_get_budget_diagnostics',
          api_endpoint: 'ledger_sql/get_budget_category_diagnostics',
          group: 'budget_category_distribution',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: '675.00 HKD' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Budget P75')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Budget P75: Utilities')).not.toBeInTheDocument()
    expect(within(tooltip).getByText('Category')).toBeInTheDocument()
    expect(within(tooltip).getByText('Utilities')).toBeInTheDocument()
    expect(within(tooltip).getByText('Period')).toBeInTheDocument()
    expect(within(tooltip).getByText('last 3 complete months')).toBeInTheDocument()
  })

  it('renders balance facts in hovercards with readable source meta', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Net Worth',
          display_value: 'HKD 325,930',
          field_path: 'balance.net_worth',
          tool_name: 'quant_get_balance',
          api_endpoint: 'ledger_sql/get_net_worth',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'HKD 325,930' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Net worth')).toBeInTheDocument()
    expect(within(tooltip).getByText('Source')).toBeInTheDocument()
    expect(within(tooltip).getByText('Net worth ledger')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Net Worth')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('quant_get_balance')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('ledger_sql/get_net_worth')).not.toBeInTheDocument()
  })

  it('renders account summary facts in hovercards with account meta', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'HSBC Premier Mastercard account balance',
          display_value: 'HKD 139,108.01',
          field_path: 'accounts.2.current_balance',
          tool_name: 'ledger_accounts_read',
          api_endpoint: 'GET /accounts/read-summary',
          calculation_method: 'Ledger account current balance',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'HKD 139,108.01' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Account balance')).toBeInTheDocument()
    expect(within(tooltip).getByText('Account')).toBeInTheDocument()
    expect(within(tooltip).getByText('HSBC Premier Mastercard')).toBeInTheDocument()
    expect(within(tooltip).getByText('Account summary')).toBeInTheDocument()
    expect(within(tooltip).queryByText('HSBC Premier Mastercard account balance')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('ledger_accounts_read')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('GET /accounts/read-summary')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('Ledger account current balance')).not.toBeInTheDocument()
  })

  it('renders period share facts in hovercards with readable target meta', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          id: 'q_008',
          source: 'calc',
          kind: 'ratio',
          label: 'Expense Share: 住房',
          display_value: '35.5%',
          field_path: 'expense_breakdown.categories.0.share_pct',
          tool_name: 'quant_get_expenses',
          calculation_method: '住房 / total expense (this_month)',
          group: 'expense_share',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: '35.5%' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Expense share')).toBeInTheDocument()
    expect(within(tooltip).getByText('Category')).toBeInTheDocument()
    expect(within(tooltip).getByText('住房')).toBeInTheDocument()
    expect(within(tooltip).getByText('Period')).toBeInTheDocument()
    expect(within(tooltip).getByText('this month')).toBeInTheDocument()
    expect(within(tooltip).getByText('Expenses by period')).toBeInTheDocument()
    expect(within(tooltip).queryByText('Expense Share: 住房')).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('quant_get_expenses')).not.toBeInTheDocument()
    expect(
      within(tooltip).queryByText('住房 / total expense (this_month)')
    ).not.toBeInTheDocument()
  })

  it('renders derived runway facts in hovercards with formula and window meta', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan
    vi.useFakeTimers()

    render(
      <FactSpan
        fact={{
          ...buildFact(),
          label: 'Zero-Income Emergency Coverage (6-mo)',
          source: 'calc',
          display_value: '13.0个月',
          field_path: 'metrics.net_worth.financial_structure.liquidity_coverage_months',
          tool_name: 'quant_deep_scan',
          calculation_method: 'Liquid assets / avg monthly expenses; assumes income stops.',
        }}
      />
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: '13.0个月' }))
    act(() => vi.advanceTimersByTime(250))

    const tooltip = screen.getByRole('tooltip')
    expect(within(tooltip).getByText('Zero-income emergency coverage')).toBeInTheDocument()
    expect(within(tooltip).getByText('Formula')).toBeInTheDocument()
    expect(within(tooltip).getByText('Liquid assets / average monthly expenses')).toBeInTheDocument()
    expect(within(tooltip).getByText('Assumption')).toBeInTheDocument()
    expect(within(tooltip).getByText('Income stops')).toBeInTheDocument()
    expect(within(tooltip).getByText('Window')).toBeInTheDocument()
    expect(within(tooltip).getByText('6 months')).toBeInTheDocument()
    expect(within(tooltip).getByText('Financial scan')).toBeInTheDocument()
    expect(
      within(tooltip).queryByText('Zero-Income Emergency Coverage (6-mo)')
    ).not.toBeInTheDocument()
    expect(within(tooltip).queryByText('quant_deep_scan')).not.toBeInTheDocument()
    expect(
      within(tooltip).queryByText('Liquid assets / avg monthly expenses; assumes income stops.')
    ).not.toBeInTheDocument()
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

  it('renders budget diagnostics in the source list without raw tool, endpoint, or fact id', () => {
    const ReferenceList = (widgets as { ReferenceList?: ComponentType<Record<string, unknown>> })
      .ReferenceList

    render(
      <ReferenceList
        defaultOpen
        facts={[
          {
            ...buildFact(),
            id: 'q_108',
            label: 'Budget Avg: Utilities',
            display_value: '623.33 HKD',
            calculation_method:
              'period=last_3_complete_months; category_type=variable_observed; active_months=3; zero_months=0',
            field_path: 'budget_diagnostics.categories.4.average',
            raw_fields: ['Utilities'],
            tool_name: 'quant_get_budget_diagnostics',
            api_endpoint: 'ledger_sql/get_budget_category_diagnostics',
            group: 'budget_category',
            query_timestamp: '2026-06-12T13:50:00',
          },
        ]}
        verifiedClaims={[
          {
            fact_id: 'q_108',
            label: 'Budget Avg: Utilities',
            source: 'quant',
            display_value: '623.33 HKD',
            numeric_value: 623.33,
            unit: 'HKD',
            match_type: 'exact',
            confidence: 1,
          },
        ]}
      />
    )

    expect(screen.getByText('Budget average')).toBeInTheDocument()
    expect(screen.getByText('623.33 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('100% exact')).toBeInTheDocument()
    expect(screen.getByText('100%')).toBeInTheDocument()
    expect(screen.queryByText('100% exact')).not.toBeInTheDocument()
    expect(screen.getByText('Category:')).toBeInTheDocument()
    expect(screen.getByText('Utilities')).toBeInTheDocument()
    expect(screen.getByText('Period:')).toBeInTheDocument()
    expect(screen.getByText('last 3 complete months')).toBeInTheDocument()
    expect(screen.getByText('Captured:')).toBeInTheDocument()
    expect(screen.getByText('Jun 12, 13:50')).toBeInTheDocument()
    expect(screen.queryByText('Budget Avg: Utilities')).not.toBeInTheDocument()
    expect(screen.queryByText('q_108')).not.toBeInTheDocument()
    expect(screen.queryByText('quant_get_budget_diagnostics')).not.toBeInTheDocument()
    expect(screen.queryByText('ledger_sql/get_budget_category_diagnostics')).not.toBeInTheDocument()
    expect(screen.queryByText(/period=last_3_complete_months/)).not.toBeInTheDocument()
  })

  it('renders period income and expense totals plus shares without raw tool metadata', () => {
    const ReferenceList = (widgets as { ReferenceList?: ComponentType<Record<string, unknown>> })
      .ReferenceList

    render(
      <ReferenceList
        defaultOpen
        facts={[
          {
            ...buildFact(),
            id: 'q_001',
            label: 'Total Income',
            display_value: '15,838.00 HKD',
            field_path: 'income_breakdown.total_income',
            tool_name: 'quant_get_income',
            api_endpoint: 'ledger_sql/get_income_by_period',
            group: 'income_total',
            query_timestamp: '2026-06-16T11:58:00',
          },
          {
            ...buildFact(),
            id: 'q_006',
            label: 'Total Expense',
            display_value: '14,655.09 HKD',
            field_path: 'expense_breakdown.total_expense',
            tool_name: 'quant_get_expenses',
            api_endpoint: 'ledger_sql/get_expenses_by_period',
            calculation_method: 'period=this_month; group_by=category',
            group: 'expense_total',
            query_timestamp: '2026-06-16T11:58:00',
          },
          {
            ...buildFact(),
            id: 'q_003',
            source: 'calc',
            kind: 'ratio',
            label: 'Income Share: 工资',
            display_value: '99.8%',
            field_path: 'income_breakdown.sources.0.share_pct',
            tool_name: 'quant_get_income',
            calculation_method: '工资 / total income (this_month)',
            group: 'income_share',
            query_timestamp: '2026-06-16T11:58:00',
            fact_scope: 'derived',
          },
          {
            ...buildFact(),
            id: 'q_008',
            source: 'calc',
            kind: 'ratio',
            label: 'Expense Share: 住房',
            display_value: '35.5%',
            field_path: 'expense_breakdown.categories.0.share_pct',
            tool_name: 'quant_get_expenses',
            calculation_method: '住房 / total expense (this_month)',
            group: 'expense_share',
            query_timestamp: '2026-06-16T11:58:00',
            fact_scope: 'derived',
          },
        ]}
      />
    )

    expect(screen.getByText('Total income')).toBeInTheDocument()
    expect(screen.getByText('Total expense')).toBeInTheDocument()
    expect(screen.getByText('Income share')).toBeInTheDocument()
    expect(screen.getByText('Expense share')).toBeInTheDocument()
    expect(screen.getByText('Income source:')).toBeInTheDocument()
    expect(screen.getByText('工资')).toBeInTheDocument()
    expect(screen.getByText('Category:')).toBeInTheDocument()
    expect(screen.getByText('住房')).toBeInTheDocument()
    expect(screen.getAllByText('Period:')).toHaveLength(3)
    expect(screen.getAllByText('this month')).toHaveLength(3)
    expect(screen.getByText('Group by:')).toBeInTheDocument()
    expect(screen.getByText('category')).toBeInTheDocument()
    expect(screen.getAllByText('Income by period')).toHaveLength(2)
    expect(screen.getAllByText('Expenses by period')).toHaveLength(2)
    expect(screen.getAllByText('Jun 16, 11:58')).toHaveLength(4)
    expect(screen.queryByText('q_001')).not.toBeInTheDocument()
    expect(screen.queryByText('q_003')).not.toBeInTheDocument()
    expect(screen.queryByText('q_006')).not.toBeInTheDocument()
    expect(screen.queryByText('quant_get_income')).not.toBeInTheDocument()
    expect(screen.queryByText('quant_get_expenses')).not.toBeInTheDocument()
    expect(screen.queryByText('ledger_sql/get_income_by_period')).not.toBeInTheDocument()
    expect(screen.queryByText('ledger_sql/get_expenses_by_period')).not.toBeInTheDocument()
    expect(screen.queryByText('period=this_month; group_by=category')).not.toBeInTheDocument()
    expect(screen.queryByText('工资 / total income (this_month)')).not.toBeInTheDocument()
    expect(screen.queryByText('住房 / total expense (this_month)')).not.toBeInTheDocument()
  })

  it('renders common quant and account facts in the source list with stable titles and readable meta', () => {
    const ReferenceList = (widgets as { ReferenceList?: ComponentType<Record<string, unknown>> })
      .ReferenceList

    render(
      <ReferenceList
        defaultOpen
        facts={[
          {
            ...buildFact(),
            id: 'q_001',
            label: 'Net Worth',
            display_value: 'HKD 325,930',
            field_path: 'balance.net_worth',
            tool_name: 'quant_get_balance',
            api_endpoint: 'ledger_sql/get_net_worth',
            query_timestamp: '2026-06-12T13:50:00',
          },
          {
            ...buildFact(),
            id: 'q_007',
            label: 'Burn Rate',
            display_value: 'HKD 2,424/月',
            field_path: 'metrics.burn_rate.mean',
            tool_name: 'quant_deep_scan',
            api_endpoint: 'ledger_sql/get_monthly_cashflow',
            query_timestamp: '2026-06-12T13:50:00',
          },
          {
            ...buildFact(),
            id: 'q_012',
            label: 'Expense: Rent',
            display_value: '116,000.00 HKD',
            field_path: 'metrics.top_expenses.0',
            raw_fields: ['Rent'],
            tool_name: 'quant_deep_scan',
            api_endpoint: 'ledger_sql/get_expenses_by_period',
            group: 'expense_category',
            query_timestamp: '2026-06-12T13:50:00',
          },
          {
            ...buildFact(),
            id: 'q_022',
            label: 'Income: Salary',
            display_value: '294,000.00 HKD',
            field_path: 'metrics.income_summary.0',
            raw_fields: ['Salary'],
            tool_name: 'quant_deep_scan',
            api_endpoint: 'ledger_sql/get_income_by_period',
            group: 'income_source',
            query_timestamp: '2026-06-12T13:50:00',
          },
          {
            ...buildFact(),
            id: 'q_024',
            label: 'HSBC Premier Mastercard account balance',
            display_value: 'HKD 139,108.01',
            field_path: 'accounts.2.current_balance',
            tool_name: 'ledger_accounts_read',
            api_endpoint: 'GET /accounts/read-summary',
            calculation_method: 'Ledger account current balance',
            query_timestamp: '2026-06-12T13:50:00',
          },
          {
            ...buildFact(),
            id: 'q_032',
            label: 'Amex Platinum card amount due',
            source: 'calc',
            display_value: 'HKD 1,289.00',
            field_path: 'accounts.7.repayment_summary.amount_due',
            tool_name: 'ledger_accounts_read',
            api_endpoint: 'GET /accounts/read-summary',
            calculation_method: 'Pending statement due or profile-based next statement forecast',
            query_timestamp: '2026-06-12T13:50:00',
          },
          {
            ...buildFact(),
            id: 'q_040',
            label: 'Budget Avg Income',
            display_value: '33,666.67 HKD',
            field_path: 'budget_diagnostics.avg_income',
            tool_name: 'quant_get_budget_diagnostics',
            api_endpoint: 'ledger_sql/get_budget_category_diagnostics',
            query_timestamp: '2026-06-12T13:50:00',
          },
        ]}
      />
    )

    expect(screen.getByText('Net worth')).toBeInTheDocument()
    expect(screen.getByText('Burn rate')).toBeInTheDocument()
    expect(screen.getByText('Expense total')).toBeInTheDocument()
    expect(screen.getByText('Income total')).toBeInTheDocument()
    expect(screen.getByText('Account balance')).toBeInTheDocument()
    expect(screen.getByText('Card amount due')).toBeInTheDocument()
    expect(screen.getByText('Budget average income')).toBeInTheDocument()
    expect(screen.getByText('Rent')).toBeInTheDocument()
    expect(screen.getByText('Salary')).toBeInTheDocument()
    expect(screen.getByText('HSBC Premier Mastercard')).toBeInTheDocument()
    expect(screen.getByText('Amex Platinum')).toBeInTheDocument()
    expect(screen.getAllByText('Jun 12, 13:50')).toHaveLength(7)
    expect(screen.queryByText('q_001')).not.toBeInTheDocument()
    expect(screen.queryByText('q_007')).not.toBeInTheDocument()
    expect(screen.queryByText('q_012')).not.toBeInTheDocument()
    expect(screen.queryByText('quant_get_balance')).not.toBeInTheDocument()
    expect(screen.queryByText('quant_deep_scan')).not.toBeInTheDocument()
    expect(screen.queryByText('ledger_accounts_read')).not.toBeInTheDocument()
    expect(screen.queryByText('ledger_sql/get_net_worth')).not.toBeInTheDocument()
    expect(screen.queryByText('ledger_sql/get_monthly_cashflow')).not.toBeInTheDocument()
    expect(screen.queryByText('ledger_sql/get_expenses_by_period')).not.toBeInTheDocument()
    expect(screen.queryByText('ledger_sql/get_income_by_period')).not.toBeInTheDocument()
    expect(screen.queryByText('GET /accounts/read-summary')).not.toBeInTheDocument()
    expect(screen.queryByText('Ledger account current balance')).not.toBeInTheDocument()
    expect(
      screen.queryByText('Pending statement due or profile-based next statement forecast')
    ).not.toBeInTheDocument()
  })

  it('renders derived calc facts in the source list without raw tool or formula strings', () => {
    const ReferenceList = (widgets as { ReferenceList?: ComponentType<Record<string, unknown>> })
      .ReferenceList

    render(
      <ReferenceList
        defaultOpen
        facts={[
          {
            ...buildFact(),
            id: 'q_005',
            label: 'Zero-Income Emergency Coverage (6-mo)',
            source: 'calc',
            display_value: '13.0个月',
            field_path: 'metrics.net_worth.financial_structure.liquidity_coverage_months',
            tool_name: 'quant_deep_scan',
            calculation_method: 'Liquid assets / avg monthly expenses; assumes income stops.',
            query_timestamp: '2026-06-12T13:50:00',
          },
          {
            ...buildFact(),
            id: 'q_006',
            label: 'Net-Burn Runway (6-mo)',
            source: 'calc',
            display_value: '∞ (收入稳定)',
            field_path: 'metrics.survival_runway.months',
            tool_name: 'quant_deep_scan',
            calculation_method: 'Liquid assets / avg monthly net burn (6-mo cash flow)',
            query_timestamp: '2026-06-12T13:50:00',
          },
          {
            ...buildFact(),
            id: 'q_011',
            label: 'Savings Rate (6-mo)',
            source: 'calc',
            display_value: '21.9%',
            field_path: 'metrics.savings_rate',
            tool_name: 'quant_deep_scan',
            calculation_method: 'avg net flow / avg income (6-mo ledger cash flow)',
            query_timestamp: '2026-06-12T13:50:00',
          },
          {
            ...buildFact(),
            id: 'q_034',
            label: 'Net-Burn Runway (3-mo)',
            source: 'calc',
            display_value: '0.0个月',
            field_path: 'metrics.survival_runway.months',
            tool_name: 'quant_get_budget_diagnostics',
            calculation_method: 'Liquid assets / avg monthly net burn (3-mo cash flow)',
            query_timestamp: '2026-06-12T13:50:00',
          },
        ]}
      />
    )

    expect(screen.getByText('Zero-income emergency coverage')).toBeInTheDocument()
    expect(screen.getAllByText('Net-burn runway')).toHaveLength(2)
    expect(screen.getByText('Savings rate')).toBeInTheDocument()
    expect(screen.getByText('Liquid assets / average monthly expenses')).toBeInTheDocument()
    expect(screen.getAllByText('Liquid assets / average monthly net burn')).toHaveLength(2)
    expect(screen.getByText('average net flow / average income')).toBeInTheDocument()
    expect(screen.getByText('6-month cash flow')).toBeInTheDocument()
    expect(screen.getByText('6-month ledger cash flow')).toBeInTheDocument()
    expect(screen.getByText('3-month cash flow')).toBeInTheDocument()
    expect(screen.getByText('Income stops')).toBeInTheDocument()
    expect(screen.getAllByText('Jun 12, 13:50')).toHaveLength(4)
    expect(screen.queryByText('q_005')).not.toBeInTheDocument()
    expect(screen.queryByText('q_034')).not.toBeInTheDocument()
    expect(screen.queryByText('quant_deep_scan')).not.toBeInTheDocument()
    expect(screen.queryByText('quant_get_budget_diagnostics')).not.toBeInTheDocument()
    expect(
      screen.queryByText('Liquid assets / avg monthly expenses; assumes income stops.')
    ).not.toBeInTheDocument()
    expect(
      screen.queryByText('avg net flow / avg income (6-mo ledger cash flow)')
    ).not.toBeInTheDocument()
  })

  it('renders unpresented facts with the current source list style', () => {
    const ReferenceList = (widgets as { ReferenceList?: ComponentType<Record<string, unknown>> })
      .ReferenceList

    render(
      <ReferenceList
        defaultOpen
        facts={[
          {
            ...buildFact(),
            id: 'q_raw',
            label: 'Monthly Expense: 2026-04 (Groceries)',
            display_value: '2,276.23 HKD',
            calculation_method: 'Sum of read-only expense transactions in the requested period',
            field_path: 'expense_breakdown.trend.1.amount',
            tool_name: 'quant_get_expenses',
            api_endpoint: 'ledger_sql/get_expenses_by_period',
          },
        ]}
      />
    )

    expect(screen.queryByText('q_raw')).not.toBeInTheDocument()
    expect(screen.getByText('Monthly Expense: 2026-04 (Groceries)')).toBeInTheDocument()
    expect(screen.getByText('Quant Get Expenses')).toBeInTheDocument()
    expect(screen.queryByText('quant_get_expenses')).not.toBeInTheDocument()
    expect(screen.queryByText('ledger_sql/get_expenses_by_period')).not.toBeInTheDocument()
    expect(
      screen.getByText('Sum of read-only expense transactions in the requested period')
    ).toBeInTheDocument()
  })
})
