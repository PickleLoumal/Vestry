import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { forecastDays, forecastFixture } from '@/test/fixtures/forecast'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { BudgetPaceKpiRow } from './BudgetPaceKpiRow'
import { MonthlyBudgetHoverCard, type MonthlyBudgetHoverSummary } from './MonthlyBudgetHoverCard'
const summary = (spent: number, projected: number | null): MonthlyBudgetHoverSummary => ({
  spent,
  budget: 20000,
  dailyBudget: 1000,
  currency: 'HKD',
  paceMarker: 0.5,
  elapsedDays: 16,
  forecast: forecastFixture({
    spent,
    projected_month_end_amount: projected,
    projected_remaining_spend: projected == null ? null : Math.max(0, projected - spent),
    remaining_budget_after_forecast: projected == null ? null : Math.max(0, 20000 - projected),
    pace_status: 'reserve',
    health: 'on_track',
    observed_daily_average: 8.75,
  }),
})
describe('monthly budget hover', () => {
  it('binds server components without reconstructing them from the displayed budget', () => {
    const line = summary(5000, 19000)
    line.forecast.projected_remaining_spend = 8000
    line.forecast.remaining_budget_after_forecast = 7000
    render(<MonthlyBudgetHoverCard id="server-components" open line={line} />)
    expect(screen.getByRole('img', { name: /Total spent:/ })).toHaveAttribute(
      'aria-label',
      'Total spent: 5,000.00 HKD; Projected spend: 8,000.00 HKD; Projected left: 7,000.00 HKD'
    )
  })
  it('shows overspend and never creates a negative bar segment', () => {
    const line = summary(21000, 24000)
    line.forecast.health = 'exhausted'
    render(<MonthlyBudgetHoverCard id="budget-hover" open line={line} />)
    expect(screen.getByText('Budget reached')).toBeInTheDocument()
    expect(screen.queryByText(/over budget$/)).not.toBeInTheDocument()
    expect(screen.getByRole('img', { name: /Total spent:/ })).toHaveAttribute(
      'aria-label',
      'Total spent: 21,000.00 HKD; Projected spend: 3,000.00 HKD; Projected left: 0.00 HKD'
    )
  })
  it('does not turn an unavailable forecast into zero or a favorable forecast', () => {
    const line = summary(5000, null)
    line.forecast.health = 'unknown'
    render(<MonthlyBudgetHoverCard id="budget-hover" open line={line} />)
    expect(screen.getByText('No estimate')).toBeInTheDocument()
    expect(screen.getByText('Projected spend · unavailable')).toBeInTheDocument()
    expect(screen.queryByText('Projected left')).not.toBeInTheDocument()
    expect(screen.queryByText('Budget left')).not.toBeInTheDocument()
  })
  it('keeps an empty month finite and prevents a negative remaining forecast', () => {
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
      forecast: forecastFixture({
        ...line.forecast,
        observed_day_count: 2,
        exhaustion_day: null,
        exhaustion_date: null,
        daily_points: forecastDays(
          [50, 90],
          [50, 140],
          Array.from({ length: 29 }, (_, i) => 150 + i * 10)
        ),
      }),
      categories: [],
    } as BudgetPlanResponse
    const { container } = render(<MonthlyBudgetHoverCard id="budget-hover" open line={line} />)
    const chart = screen.getByRole('slider', {
      name: 'Total budget daily budget progress',
    })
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
      screen.queryByRole('group', {
        name: 'Historical monthly spending percentiles',
      })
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
  const line = summary(13654.15, 18461.46)
  line.budget = 25000
  line.forecast = {
    ...line.forecast,
    health: 'watch',
    historical_risk_pct: 34.1,
    historical_risk_band: 'watch',
    reserve_amount: 0,
    headroom_ratio: 2.36,
  }
  const plan = {
    forecast: line.forecast,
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
