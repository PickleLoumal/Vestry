import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { FactRow } from '@/shared/api/streaming'
import { ReferenceList } from './ReferenceList'

const fact = (over: Partial<FactRow> & Pick<FactRow, 'id' | 'fact_scope'>): FactRow => ({
  source: 'quant',
  kind: 'metric',
  label: over.id,
  display_value: 'HKD 1',
  query_timestamp: '2026-05-30T00:00:00Z',
  ...over,
})

afterEach(() => vi.useRealTimers())

describe('ReferenceList grouping by fact_scope', () => {
  it('keeps the located fact focused until the user scrolls', () => {
    vi.useFakeTimers()
    const scrollIntoView = vi.fn()
    const onFocusRelease = vi.fn()
    const facts = [
      fact({ id: 'q_selected', fact_scope: 'derived', label: 'Selected fact' }),
      fact({ id: 'q_other', fact_scope: 'derived', label: 'Other fact' }),
    ]

    const { rerender } = render(<ReferenceList layout="page" facts={facts} />)
    const selectedRow = document.querySelector('[data-fact-row-id="q_selected"]')
    expect(selectedRow).not.toBeNull()
    Object.defineProperty(selectedRow as Element, 'scrollIntoView', {
      configurable: true,
      value: scrollIntoView,
    })

    rerender(
      <ReferenceList
        layout="page"
        facts={facts}
        selectedFactId="q_selected"
        onFocusRelease={onFocusRelease}
      />
    )

    const otherRow = document.querySelector('[data-fact-row-id="q_other"]')
    expect(selectedRow).toHaveAttribute('data-selected', 'true')
    expect(selectedRow).not.toHaveClass('bg-[#F4FF70]')
    expect(selectedRow).not.toHaveClass('opacity-30')
    expect(otherRow).not.toHaveAttribute('data-selected')
    expect(otherRow).toHaveClass('opacity-30')
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'center' })

    act(() => vi.advanceTimersByTime(2000))
    expect(otherRow).toHaveClass('opacity-30')
    expect(selectedRow).toHaveAttribute('data-selected', 'true')

    fireEvent.wheel(document)
    expect(onFocusRelease).toHaveBeenCalledTimes(1)
    expect(selectedRow).not.toHaveAttribute('data-selected')
    expect(otherRow).not.toHaveClass('opacity-30')
  })

  it('renders scope sections in fixed order with counts when scopes are mixed', () => {
    const facts: FactRow[] = [
      fact({ id: 'q_001', fact_scope: 'derived', label: 'Net Benefit', display_order: 2 }),
      fact({ id: 'q_002', fact_scope: 'user_financial', label: 'Net Worth', display_order: 1 }),
      fact({ id: 'q_003', fact_scope: 'external_market', label: 'TSLA Price', source: 'scout' }),
      fact({ id: 'q_004', fact_scope: 'user_financial', label: 'Liquid Assets', display_order: 2 }),
    ]

    render(<ReferenceList layout="page" facts={facts} />)

    const headings = screen.getAllByText(/Your finances|Market data|Derived/)
    expect(headings.map((n) => n.textContent)).toEqual(['Your finances', 'Market data', 'Derived'])

    const finances = screen.getByTestId('evidence-group-user_financial')
    expect(within(finances).getByText('(2)')).toBeInTheDocument()
    expect(screen.getByTestId('evidence-group-external_market')).toBeInTheDocument()
    expect(screen.getByTestId('evidence-group-derived')).toBeInTheDocument()
  })

  it('sorts rows inside a group by display_order', () => {
    const facts: FactRow[] = [
      fact({ id: 'q_001', fact_scope: 'user_financial', label: 'Second', display_order: 2 }),
      fact({ id: 'q_002', fact_scope: 'external_market', label: 'Other' }),
      fact({ id: 'q_003', fact_scope: 'user_financial', label: 'First', display_order: 1 }),
    ]

    render(<ReferenceList layout="page" facts={facts} />)

    const finances = screen.getByTestId('evidence-group-user_financial')
    const rendered = within(finances)
      .getAllByText(/First|Second/)
      .map((n) => n.textContent)
    expect(rendered).toEqual(['First', 'Second'])
  })

  it('stays flat (no section headers) when only one scope is present', () => {
    const facts: FactRow[] = [
      fact({ id: 'q_001', fact_scope: 'user_financial', label: 'Net Worth' }),
      fact({ id: 'q_002', fact_scope: 'user_financial', label: 'Liquid Assets' }),
    ]

    render(<ReferenceList layout="page" facts={facts} />)

    expect(screen.queryByText('Your finances')).not.toBeInTheDocument()
    expect(screen.queryByTestId('evidence-group-user_financial')).not.toBeInTheDocument()
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(screen.getByText('Liquid Assets')).toBeInTheDocument()
  })

  it('renders recent spending read summary facts with the current fact row style', () => {
    const facts: FactRow[] = [
      fact({
        id: 'q_012',
        fact_scope: 'user_financial',
        label: 'Recent spending total (HKD)',
        display_value: 'HKD 2,504.60',
        tool_name: 'ledger_recent_spending_read',
        api_endpoint: 'GET /transactions/recent-spending',
        group: 'recent_spending_summary',
        field_path: 'currency_totals.0.amount',
        metadata: {
          metric_type: 'recent_spending_total',
          transaction_count: 12,
          period_start_date: '2026-07-01',
          period_end_date: '2026-07-03',
        },
      }),
    ]

    render(<ReferenceList layout="page" facts={facts} />)

    expect(screen.queryByText('q_012')).not.toBeInTheDocument()
    expect(screen.getByText('Recent spending total')).toBeInTheDocument()
    expect(screen.getByText('HKD 2,504.60')).toBeInTheDocument()
    expect(screen.getByText('2026-07-01 to 2026-07-03')).toBeInTheDocument()
    expect(screen.getByText('Recent spending lookup')).toBeInTheDocument()
    expect(screen.queryByText('ledger_recent_spending_read')).not.toBeInTheDocument()
    expect(screen.queryByText('GET /transactions/recent-spending')).not.toBeInTheDocument()
  })

  it('renders recent spending read transaction facts without the q-id column', () => {
    const facts: FactRow[] = [
      fact({
        id: 'q_013',
        fact_scope: 'user_financial',
        label: 'Codex expense (2026-07-03)',
        display_value: 'HKD 780.00',
        tool_name: 'ledger_recent_spending_read',
        api_endpoint: 'GET /transactions/recent-spending',
        group: 'recent_spending_items',
        field_path: 'items.0.amount',
        metadata: {
          transaction_description: 'Codex',
          transaction_type: 'expense',
          transaction_date: '2026-07-03',
          account_name: 'HSBC Mastercard',
          category: 'Daily Expenses',
        },
      }),
    ]

    render(<ReferenceList layout="page" facts={facts} />)

    expect(screen.queryByText('q_013')).not.toBeInTheDocument()
    expect(screen.getByText('Expense transaction')).toBeInTheDocument()
    expect(screen.getByText('Codex')).toBeInTheDocument()
    expect(screen.getByText('Daily Expenses')).toBeInTheDocument()
    expect(screen.getByText('HSBC Mastercard')).toBeInTheDocument()
    expect(screen.getByText('HKD 780.00')).toBeInTheDocument()
  })

  it('keeps unpresented facts on the same compact row structure', () => {
    const facts: FactRow[] = [
      fact({
        id: 'q_999',
        fact_scope: 'derived',
        label: 'Legacy Metric',
        display_value: '42 HKD',
        tool_name: 'custom_read_tool',
        calculation_method: 'Recorded value',
      }),
    ]

    render(<ReferenceList layout="page" facts={facts} />)

    expect(screen.queryByText('q_999')).not.toBeInTheDocument()
    expect(screen.getByText('Legacy Metric')).toBeInTheDocument()
    expect(screen.getByText('42 HKD')).toBeInTheDocument()
    expect(screen.getByText('Custom Read Tool')).toBeInTheDocument()
    expect(screen.getByText('Recorded value')).toBeInTheDocument()
    expect(screen.queryByText('custom_read_tool')).not.toBeInTheDocument()
  })
})
