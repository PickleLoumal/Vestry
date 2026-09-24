import type { CategoryMatrixResponse } from '@/components/transactions/types'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CategoryMatrixTable, type SelectedMatrixCell } from '../CategoryMatrixTable'

function cell(period: string, income: number, expense: number, expenseMomPct?: number | null) {
  // biome-ignore lint/style/useNamingConvention: fixture mirrors backend API wire shape.
  return { period, income, expense, expense_mom_pct: expenseMomPct }
}

const MONTHS = ['2026-04', '2026-05', '2026-06']

function buildData(): CategoryMatrixResponse {
  // biome-ignore lint/style/useNamingConvention: fixture mirrors backend API wire shape.
  return {
    months: MONTHS,
    currency: 'HKD',
    cash_series: [8000, 9000, 10000],
    net_series: [500, 700, 750],
    burn_series: [0, 0, 0],
    expense_mom_pct_series: [null, 75, 25],
    zero_income_coverage_series: [4, 3, 2.5],
    survival_runway_series: [null, null, 125.02],
    rows: [
      {
        category_id: 'inc-parent',
        category_name: 'Earnings',
        category_path: 'Earnings',
        parent_id: null,
        type: 'income',
        icon_key: null,
        depth: 0,
        monthly: [cell('2026-04', 5000, 0), cell('2026-05', 6000, 0), cell('2026-06', 7000, 0, 20)],
      },
      {
        category_id: 'inc-child',
        category_name: 'Salary',
        category_path: 'Earnings / Salary',
        parent_id: 'inc-parent',
        type: 'income',
        icon_key: null,
        depth: 1,
        monthly: [cell('2026-04', 5000, 0), cell('2026-05', 6000, 0), cell('2026-06', 7000, 0)],
      },
      {
        category_id: 'exp-parent',
        category_name: 'Food',
        category_path: 'Food',
        parent_id: null,
        type: 'expense',
        icon_key: null,
        depth: 0,
        monthly: [
          cell('2026-04', 0, 2000, null),
          cell('2026-05', 0, 3000, 50),
          cell('2026-06', 0, 4000, 33.33),
        ],
      },
      {
        category_id: 'exp-transport',
        category_name: 'Transport',
        category_path: 'Transport',
        parent_id: null,
        type: 'expense',
        icon_key: null,
        depth: 0,
        monthly: [cell('2026-04', 0, 500), cell('2026-05', 0, 600), cell('2026-06', 0, 700)],
      },
    ],
  }
}

describe('CategoryMatrixTable', () => {
  it('does not present unclassified cash as infinite runway', () => {
    const data = buildData()
    data.cash_series = [null, null, null]
    data.gross_runway_series = [null, null, null]
    data.net_runway_series = [null, null, null]
    data.stable_runway_series = [null, null, null]
    render(
      <CategoryMatrixTable
        data={data}
        reportingCurrency="HKD"
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )
    expect(screen.queryByText('∞')).not.toBeInTheDocument()
    expect(screen.getAllByText('–').length).toBeGreaterThan(3)
    expect(screen.getByText('Total income')).toBeInTheDocument()
  })

  it('renders summary rows, sections and top-level categories', () => {
    render(
      <CategoryMatrixTable
        reportingCurrency="HKD"
        data={buildData()}
        reportingCurrency="HKD"
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )

    expect(screen.getByText('Cash')).toBeInTheDocument()
    expect(screen.getByText('Financial ratios')).toBeInTheDocument()
    expect(screen.getByText('Net change')).toBeInTheDocument()
    expect(screen.getByText('Burn')).toBeInTheDocument()
    expect(screen.getByText('Zero-income coverage')).toBeInTheDocument()
    expect(screen.getByText('Survival runway')).toBeInTheDocument()
    expect(screen.getByText('Income')).toBeInTheDocument()
    expect(screen.getByText('Expenses')).toBeInTheDocument()
    expect(screen.getByText('Total income')).toBeInTheDocument()
    expect(screen.getByText('Total expenses')).toBeInTheDocument()
    // Income/Expense sections expanded by default => roots visible.
    expect(screen.getByText('Earnings')).toBeInTheDocument()
    expect(screen.getByText('Food')).toBeInTheDocument()
    // Child stays collapsed until its parent is expanded.
    expect(screen.queryByText('Salary')).not.toBeInTheDocument()
  })

  it('renders backend-computed burn and canonical coverage series', () => {
    render(
      <CategoryMatrixTable
        reportingCurrency="HKD"
        data={buildData()}
        reportingCurrency="HKD"
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )

    expect(screen.getByText('4.0m')).toBeInTheDocument()
    expect(screen.getByText('2.5m')).toBeInTheDocument()
    expect(screen.getAllByText('∞')).toHaveLength(2)
    expect(screen.getByText('125m')).toBeInTheDocument()
  })

  it('hides backend-computed MoM percentages in the matrix', () => {
    render(
      <CategoryMatrixTable
        reportingCurrency="HKD"
        data={buildData()}
        reportingCurrency="HKD"
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )

    expect(screen.queryByText('+50.0% MoM')).not.toBeInTheDocument()
    expect(screen.queryByText('+33.3% MoM')).not.toBeInTheDocument()
    expect(screen.queryByText('+75.0% MoM')).not.toBeInTheDocument()
    expect(screen.queryByText('+25.0% MoM')).not.toBeInTheDocument()
    expect(screen.queryByText('+20.0% MoM')).not.toBeInTheDocument()
  })

  it('expands a category row to reveal its children', () => {
    render(
      <CategoryMatrixTable
        reportingCurrency="HKD"
        data={buildData()}
        reportingCurrency="HKD"
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )

    const expandButtons = screen.getAllByRole('button', { name: 'Expand' })
    fireEvent.click(expandButtons[0])
    expect(screen.getByText('Salary')).toBeInTheDocument()
  })

  it('invokes onSelectCell when a drillable cell is clicked', () => {
    const onSelectCell = vi.fn<(cell: SelectedMatrixCell | null) => void>()
    render(
      <CategoryMatrixTable
        reportingCurrency="HKD"
        data={buildData()}
        reportingCurrency="HKD"
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={onSelectCell}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: /7,000\.00/ }))

    expect(onSelectCell).toHaveBeenCalledWith({
      categoryId: 'inc-parent',
      rootCategoryId: 'inc-parent',
      categoryName: 'Earnings',
      categoryPath: 'Earnings',
      type: 'income',
      period: '2026-06',
    })
  })

  it('keeps historical parent identities separate when a category changes sides', () => {
    const data = buildData()
    const first = data.rows[2]
    const second = data.rows[3]
    data.rows.push(
      { ...first, parent_id: second.category_id, depth: 1, category_path: 'Transport / Food' },
      { ...second, parent_id: first.category_id, depth: 1, category_path: 'Food / Transport' }
    )
    const onSelectCell = vi.fn()
    render(
      <CategoryMatrixTable
        data={data}
        reportingCurrency="HKD"
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={onSelectCell}
      />
    )
    const food = screen.getByText('Food').closest('tr')!
    fireEvent.click(food.querySelector('button[aria-label="Expand"]')!)
    expect(screen.getAllByText('Transport')).toHaveLength(2)
    const child = screen.getAllByText('Transport')[0].closest('tr')!
    fireEvent.click(child.querySelectorAll('td button')[0])
    expect(onSelectCell).toHaveBeenLastCalledWith(
      expect.objectContaining({
        categoryId: 'exp-transport',
        rootCategoryId: 'exp-parent',
      })
    )
  })

  it('renders the error state', () => {
    render(
      <CategoryMatrixTable
        reportingCurrency="HKD"
        data={null}
        reportingCurrency="HKD"
        isLoading={false}
        isError
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )
    expect(screen.getByText(/Could not load the ledger matrix/)).toBeInTheDocument()
  })

  it('preserves four-decimal reporting-currency amounts', () => {
    const data = buildData()
    data.currency = 'CLF'
    data.rows[0].monthly[2].income = 7000.1234

    render(
      <CategoryMatrixTable
        data={data}
        reportingCurrency="CLF"
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: /7,000\.1234/ })).toBeInTheDocument()
  })
})
