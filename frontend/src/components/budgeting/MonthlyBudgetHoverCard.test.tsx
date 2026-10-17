import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { BudgetPaceKpiRow } from './BudgetPaceKpiRow'
import {
  MonthlyBudgetHoverCard,
  type MonthlyBudgetHoverSummary,
  budgetHoverComposition,
} from './MonthlyBudgetHoverCard'

const summary = (spent: number, projected: number | null): MonthlyBudgetHoverSummary => ({
  spent,
  budget: 20_000,
  dailyBudget: 1_000,
  currency: 'HKD',
  paceMarker: 0.5,
  elapsedDays: 16,
  pace: {
    projected_month_end_amount: projected,
    status: 'reserve',
    health: 'on_track',
  } as MonthlyBudgetHoverSummary['pace'],
})

describe('monthly budget hover', () => {
  it('partitions budget without adding the daily average or counting actuals twice', () => {
    expect(budgetHoverComposition(summary(5_000, 17_500))).toEqual({
      spent: 5_000,
      remainingSpend: 12_500,
      remainingBudget: 2_500,
      total: 20_000,
    })
  })

  it('shows overspend and never creates a negative bar segment', () => {
    const line = summary(21_000, 24_000)
    line.pace.health = 'exhausted'
    expect(budgetHoverComposition(line)).toEqual({
      spent: 21_000,
      remainingSpend: 3_000,
      remainingBudget: 0,
      total: 24_000,
    })
    render(<MonthlyBudgetHoverCard id="budget-hover" open line={line} />)
    expect(screen.getByText('Budget reached')).toBeInTheDocument()
    expect(screen.queryByText(/over budget$/)).not.toBeInTheDocument()
    expect(screen.getByRole('img', { name: /Total spent:/ })).toHaveAttribute(
      'aria-label',
      'Total spent: 21,000.00 HKD; Projected spend: 3,000.00 HKD; Projected left: 0.00 HKD'
    )
  })

  it('does not turn an unavailable forecast into zero or a favorable forecast', () => {
    const line = summary(5_000, null)
    line.pace.health = 'unknown'
    expect(budgetHoverComposition(line)).toEqual({
      spent: 5_000,
      remainingSpend: null,
      remainingBudget: 15_000,
      total: 20_000,
    })
    render(<MonthlyBudgetHoverCard id="budget-hover" open line={line} />)
    expect(screen.getByText('No estimate')).toBeInTheDocument()
    expect(screen.getByText('Projected spend · unavailable')).toBeInTheDocument()
    expect(screen.queryByText('Projected left')).not.toBeInTheDocument()
    expect(screen.getByText('Budget left')).toBeInTheDocument()
  })

  it('keeps an empty month finite and prevents a negative remaining forecast', () => {
    expect(budgetHoverComposition(summary(0, 0))).toMatchObject({
      spent: 0,
      remainingSpend: 0,
      remainingBudget: 20_000,
    })
    expect(budgetHoverComposition(summary(5_000, 4_000))).toMatchObject({
      spent: 5_000,
      remainingSpend: 0,
      remainingBudget: 15_000,
    })
    render(
      <MonthlyBudgetHoverCard id="budget-hover" open line={{ ...summary(0, 0), elapsedDays: 0 }} />
    )
    expect(screen.queryByText(/Daily avg\./)).not.toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /Spending pace:/ })).not.toBeInTheDocument()
  })

  it('places legends above the top amounts and keeps a stable chart preview', () => {
    const line = summary(140, 430)
    line.plan = {
      month: '2026-10',
      period_start: '2026-10-01',
      period_end: '2026-10-31',
      as_of_date: '2026-10-02',
      period_day_count: 31,
      total_amount: line.budget,
      spent: line.spent,
      currency: 'HKD',
      utilization_pct: 0.7,
      pace: line.pace,
      categories: [],
      progress: {
        observed_day_count: 2,
        daily_spend: [50, 90],
        cumulative_spend: [50, 140],
        projected_cumulative_spend: Array.from({ length: 29 }, (_, i) => 150 + i * 10),
        exhaustion_day: null,
        exhaustion_date: null,
      },
    } as BudgetPlanResponse
    const { container } = render(<MonthlyBudgetHoverCard id="budget-hover" open line={line} />)
    const chart = screen.getByRole('slider', { name: 'Total budget daily budget progress' })
    expect(container.querySelector('.budget-progress-legend')).not.toBeInTheDocument()
    expect(
      chart.compareDocumentPosition(screen.getByText('Overview')) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
    expect(screen.getByText('Projection').parentElement).toHaveTextContent('430.00 HKD')
    expect(screen.queryByText(/Daily avg\./)).not.toBeInTheDocument()
    const average = screen.getByLabelText('Daily average: 8.75 HKD')
    expect(average).toHaveAttribute('y1', average.getAttribute('y2'))
    expect(Number(average.getAttribute('y1'))).toBeCloseTo(170 - (8.75 / 90) * 132 * 0.3)

    expect(screen.queryByText('Progress')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('group', { name: 'Historical monthly spending percentiles' })
    ).not.toBeInTheDocument()
    fireEvent.focus(chart)
    const preview = screen.getByRole('tooltip')
    expect(preview).toHaveClass('vestry-anchored-preview', 'budget-progress-tooltip')
    expect(within(preview).getByLabelText('Daily spend')).toHaveTextContent('90 HKD')
    fireEvent.keyDown(chart, { key: 'ArrowRight' })
    expect(screen.getByRole('tooltip')).toBe(preview)
    expect(within(preview).getByLabelText('Projected cumulative spend')).toHaveTextContent(
      '150 HKD'
    )
    fireEvent.keyDown(chart, { key: 'End' })
    expect(within(preview).getByLabelText('Projected cumulative spend')).toHaveTextContent(
      '430 HKD'
    )
    fireEvent.blur(chart)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  })
})

it('uses the same server watch decision for the screenshot risk KPI and hover', () => {
  const line = summary(13_654.15, 18_461.46)
  line.budget = 25_000
  line.pace = {
    ...line.pace,
    health: 'watch',
    historical_risk_pct: 34.1,
    historical_risk_band: 'watch',
    reserve_amount: 0,
    headroom_ratio: 2.36,
  }
  const plan = {
    pace: line.pace,
    currency: 'HKD',
    daily_budget_amount: 756.39,
  } as BudgetPlanResponse
  render(
    <>
      <BudgetPaceKpiRow plan={plan} />
      <MonthlyBudgetHoverCard id="same-risk" open line={line} />
    </>
  )
  expect(screen.getAllByText('Watch')).toHaveLength(2)
  expect(screen.getByText('34.1%')).toBeInTheDocument()
  expect(screen.queryByText('On track')).not.toBeInTheDocument()
})
