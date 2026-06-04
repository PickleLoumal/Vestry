import type { CategoryMatrixResponse } from '@/components/transactions/types'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CategoryMatrixTable, type SelectedMatrixCell } from '../CategoryMatrixTable'

function cell(period: string, income: number, expense: number) {
  return { period, income, expense }
}

const MONTHS = ['2026-04', '2026-05', '2026-06']

function buildData(): CategoryMatrixResponse {
  return {
    months: MONTHS,
    currency: 'HKD',
    cash_series: [8000, 9000, 10000],
    net_series: [500, 700, 750],
    burn_series: [0, 0, 0],
    gross_runway_series: [4, 3, 2.5],
    net_runway_series: [null, null, null],
    rows: [
      {
        category_id: 'inc-parent',
        category_name: 'Earnings',
        category_path: 'Earnings',
        parent_id: null,
        type: 'income',
        icon_key: null,
        depth: 0,
        monthly: [cell('2026-04', 5000, 0), cell('2026-05', 6000, 0), cell('2026-06', 7000, 0)],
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
        monthly: [cell('2026-04', 0, 2000), cell('2026-05', 0, 3000), cell('2026-06', 0, 4000)],
      },
    ],
  }
}

describe('CategoryMatrixTable', () => {
  it('renders summary rows, sections and top-level categories', () => {
    render(
      <CategoryMatrixTable
        data={buildData()}
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )

    expect(screen.getByText('Cash')).toBeInTheDocument()
    expect(screen.getByText('Net change')).toBeInTheDocument()
    expect(screen.getByText('Burn')).toBeInTheDocument()
    expect(screen.getByText('Gross runway')).toBeInTheDocument()
    expect(screen.getByText('Net runway')).toBeInTheDocument()
    expect(screen.getByText('Income')).toBeInTheDocument()
    expect(screen.getByText('Expenses')).toBeInTheDocument()
    // Income/Expense sections expanded by default => roots visible.
    expect(screen.getByText('Earnings')).toBeInTheDocument()
    expect(screen.getByText('Food')).toBeInTheDocument()
    // Child stays collapsed until its parent is expanded.
    expect(screen.queryByText('Salary')).not.toBeInTheDocument()
  })

  it('renders backend-computed burn and both runway series', () => {
    // burn_series all 0 => "—"; gross_runway_series [4,3,2.5] => "4.0m"/"2.5m";
    // net_runway_series all null => ∞ in every month.
    render(
      <CategoryMatrixTable
        data={buildData()}
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )

    expect(screen.getByText('4.0m')).toBeInTheDocument()
    expect(screen.getByText('2.5m')).toBeInTheDocument()
    // Net runway is infinite in every surplus month.
    expect(screen.getAllByText('∞').length).toBeGreaterThanOrEqual(3)
  })

  it('expands a category row to reveal its children', () => {
    render(
      <CategoryMatrixTable
        data={buildData()}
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
        data={buildData()}
        isLoading={false}
        isError={false}
        selectedCell={null}
        onSelectCell={onSelectCell}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: /7K/ }))

    expect(onSelectCell).toHaveBeenCalledWith({
      categoryId: 'inc-parent',
      categoryName: 'Earnings',
      categoryPath: 'Earnings',
      type: 'income',
      period: '2026-06',
    })
  })

  it('renders the error state', () => {
    render(
      <CategoryMatrixTable
        data={null}
        isLoading={false}
        isError
        selectedCell={null}
        onSelectCell={vi.fn()}
      />
    )
    expect(screen.getByText(/Could not load the ledger matrix/)).toBeInTheDocument()
  })
})
