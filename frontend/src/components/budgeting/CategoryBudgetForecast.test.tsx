import {
  DEFAULT_ICON_APPEARANCE,
  ICON_APPEARANCE_STORAGE_KEY,
  parseIconAppearanceDocument,
  saveIconAppearance,
} from '@/components/icons/iconAppearance'
import { CategoryIconPreview } from '@/features/categories/categoryIcons'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { BudgetForecast } from '@/shared/api/generated/model/budgetForecast'
import { forecastDays, forecastFixture } from '@/test/fixtures/forecast'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render as renderUI, screen, within } from '@testing-library/react'
import type { ReactElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { CategoryBudgetForecast } from './CategoryBudgetForecast'
import { budgetPeriodTransactionsQuery } from './budgetPeriodTransactionsQuery'
vi.mock('./BudgetPeriodTransactions', () => ({
  BudgetPeriodTransactions: () => null,
}))
vi.mock('./BudgetUtilizationHistory', () => ({
  BudgetMonthlySpending: ({
    categoryId,
  }: {
    categoryId: string
  }) => <section aria-label="Monthly spending" data-category-id={categoryId} />,
}))
vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({
    data: {
      items: [
        { id: 'food', color: '#26B5CE', is_leaf: false },
        { id: 'travel', color: '#4CB782', is_leaf: true },
        {
          id: 'meals',
          color: '#EC4899',
          icon_key: 'vestry:food_apple',
          is_leaf: true,
        },
      ],
    },
  }),
}))
function render(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  for (const category of plan.categories) {
    client.setQueryData(budgetPeriodTransactionsQuery(plan, category.category_id).queryKey, {
      pages: [{ transactions: [], total: 0, page: 1, limit: 5 }],
      pageParams: [1],
    })
  }
  return renderUI(ui, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  })
}
const forecast: BudgetForecast = forecastFixture({
  pending_amount: 25,
  committed_amount: 125,
  commitments_available: true,
  period_state: 'current',
  observed_day_count: 10,
  rate_sample_day_count: 9,
  daily_rate: 10,
  even_daily_amount: 10,
  remaining_daily_amount: 10,
  projected_month_end_amount: 310,
  actual_pct: (100 / 310) * 100,
  projected_utilization_pct: 100,
  pace_ratio: 1,
  exhaustion_day: 31,
  exhaustion_date: '2026-10-31',
  daily_points: forecastDays(
    Array(10).fill(10),
    Array.from({ length: 10 }, (_, i) => (i + 1) * 10),
    Array.from({ length: 21 }, (_, i) => 110 + i * 10)
  ),
})
const plan = {
  month: '2026-10',
  period_start: '2026-10-01',
  period_end: '2026-10-31',
  as_of_date: '2026-10-10',
  period_day_count: 31,
  currency: 'HKD',
  categories: [
    {
      category_id: 'food',
      category_name: 'Food',
      allocated_amount: 310,
      spent: 100,
      remaining: 210,
      forecast,
    },
    {
      category_id: 'travel',
      category_name: 'Travel',
      allocated_amount: 150,
      spent: 100,
      remaining: 50,
      forecast: forecastFixture({
        ...forecast,
        actual_pct: (100 / 150) * 100,
        projected_utilization_pct: (310 / 150) * 100,
        exhaustion_day: 15,
        exhaustion_date: '2026-10-15',
      }),
    },
  ],
} as BudgetPlanResponse
describe('category forecast selection', () => {
  it('uses the same saved category colors as Categories for rows, headings and subcategories', () => {
    const previous = parseIconAppearanceDocument(
      JSON.parse(localStorage.getItem(ICON_APPEARANCE_STORAGE_KEY) ?? 'null')
    )
    saveIconAppearance({
      defaults: { ...DEFAULT_ICON_APPEARANCE, mode: 'monochrome' },
      overrides: {},
    })
    let view: ReturnType<typeof render> | undefined
    try {
      view = render(
        <>
          <div data-testid="saved-category-preview">
            <CategoryIconPreview name="Food" color="#26B5CE" size={16} />
            <CategoryIconPreview
              name="Meals"
              iconKey="vestry:food_apple"
              color="#EC4899"
              size={16}
            />
          </div>
          <CategoryBudgetForecast
            plan={{
              ...plan,
              categories: [
                {
                  ...plan.categories[0],
                  subcategories: [
                    {
                      category_id: 'meals',
                      category_name: 'Meals',
                      spent: 40.25,
                      share_pct: 40.25,
                    },
                  ],
                },
              ],
            }}
          />
        </>
      )
      const reference = screen.getByTestId('saved-category-preview').querySelectorAll('svg')
      const row = screen.getByRole('button', { name: /Food/ }).querySelector('svg')
      const heading = screen.getByRole('heading', { name: 'Food' }).querySelector('svg')
      const child = screen
        .getByRole('region', { name: 'Subcategory spending' })
        .querySelector('svg')
      expect(row?.style.color).toBe(reference[0].style.color)
      expect(heading?.style.color).toBe(reference[0].style.color)
      expect(child).toHaveAttribute('data-vestry-icon', 'food_apple')
      expect(child?.style.color).toBe(reference[1].style.color)
    } finally {
      view?.unmount()
      saveIconAppearance(previous)
    }
  })
  it('aligns Today with the timeline marker using the same date position', () => {
    const { container } = render(<CategoryBudgetForecast plan={plan} focusedCategoryId="travel" />)
    const label = screen.getByText('Today · Oct 10')
    const marker = container.querySelector<HTMLElement>('.category-forecast-now')
    expect(label.style.left).toBe(marker?.style.left)
    expect(label.style.left).toBe(`${(10 / 31) * 100}%`)
  })
  it('shows only the notification category timeline and its full detail panel', () => {
    const { container } = render(<CategoryBudgetForecast plan={plan} focusedCategoryId="travel" />)
    expect(container.querySelectorAll('.category-forecast-button')).toHaveLength(1)
    expect(screen.getByRole('region', { name: 'Travel forecast details' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Food forecast details' })).not.toBeInTheDocument()
    expect(container.querySelector('.category-forecast-focused')).toBeInTheDocument()
  })
  it('does not substitute another category when the notification category is missing', () => {
    render(<CategoryBudgetForecast plan={plan} focusedCategoryId="deleted" />)
    expect(screen.queryByRole('region', { name: 'Food forecast details' })).not.toBeInTheDocument()
    expect(screen.getByText('No budgetable categories to track.')).toBeInTheDocument()
  })
  it('shows the selected category history and clears it when the next category has none', () => {
    const { container } = render(
      <CategoryBudgetForecast
        plan={{
          ...plan,
          categories: [
            {
              ...plan.categories[0],
              allocation_stats: {
                months: ['2026-08', '2026-09'],
                mean_amount: 11564.12,
                three_month_average_amount: 10608.19,
                standard_deviation_amount: 8568.48,
                coefficient_of_variation: 0.74,
                p50_amount: 9000.25,
                p75_amount: 16528.93,
                p90_amount: 22400.99,
                p95_amount: 24303.86,
                sample_month_count: 2,
                active_months: 2,
                zero_months: 0,
              },
            },
            plan.categories[1],
          ],
        }}
      />
    )
    const history = screen.getByRole('region', {
      name: 'Historical spending statistics',
    })
    const value = (label: string) => within(history).getByText(label).nextElementSibling
    expect(value('Window')).toHaveTextContent('2 mo')
    expect(value('Zero')).toHaveTextContent('0 mo')
    expect(value('Mean')).toHaveTextContent('11,564.12 HKD')
    expect(value('P95 tail')).toHaveTextContent('24,303.86 HKD')
    expect(value('CV')).toHaveTextContent('74%')
    const median = screen.getByRole('button', { name: 'Show P50 on chart' })
    expect(median).toHaveTextContent('9,000.25 HKD')
    expect(container.querySelectorAll('.budget-progress-percentile')).toHaveLength(0)
    for (const label of ['P50', 'P75', 'P90']) {
      fireEvent.click(screen.getByRole('button', { name: `Show ${label} on chart` }))
    }
    expect(median).toHaveAttribute('aria-pressed', 'true')
    const lines = container.querySelectorAll('.budget-progress-percentile')
    expect(lines).toHaveLength(3)
    expect(lines[0]).toHaveAttribute('data-percentile-amount', '9000.25')
    for (const line of lines) {
      expect(Number(line.getAttribute('y1'))).toBeGreaterThanOrEqual(38)
      expect(Number(line.getAttribute('y1'))).toBeLessThanOrEqual(170)
      expect(line.getAttribute('y1')).toBe(line.getAttribute('y2'))
    }
    fireEvent.click(median)
    expect(median).toHaveAttribute('aria-pressed', 'false')
    expect(container.querySelectorAll('.budget-progress-percentile')).toHaveLength(2)
    fireEvent.click(screen.getByRole('button', { name: /Travel/ }))
    expect(container.querySelectorAll('.budget-progress-percentile')).toHaveLength(0)
    expect(screen.getByRole('button', { name: 'Show P75 on chart' })).toBeDisabled()
    expect(
      screen.queryByRole('region', { name: 'Historical spending statistics' })
    ).not.toBeInTheDocument()
  })
  it('switches chart and daily spending details by category ID and recovers from removed categories', () => {
    const { rerender } = render(<CategoryBudgetForecast plan={plan} />)
    expect(screen.getByRole('region', { name: 'Food forecast details' })).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /Food/ }).querySelector('[data-vestry-icon="food"]')
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Food' }).querySelector('[data-vestry-icon="food"]')
    ).toBeInTheDocument()
    const graph = screen.getByRole('img')
    const travel = screen.getByRole('button', { name: /Travel/ })
    fireEvent.click(travel)
    expect(travel).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('img')).toBe(graph)
    expect(screen.getByRole('region', { name: 'Travel forecast details' })).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Travel' }).querySelector('[data-vestry-icon="travel"]')
    ).toBeInTheDocument()
    expect(
      screen.getByRole('img', { name: /Travel: 67% used. Runs out Oct 15/ })
    ).toBeInTheDocument()
    rerender(<CategoryBudgetForecast plan={{ ...plan, categories: [plan.categories[0]] }} />)
    expect(screen.getByRole('region', { name: 'Food forecast details' })).toBeInTheDocument()
  })
  it('does not invent a history curve for unavailable daily data', () => {
    render(
      <CategoryBudgetForecast
        plan={{
          ...plan,
          categories: [
            {
              ...plan.categories[0],
              forecast: forecastFixture({
                availability: 'unavailable',
                health: 'unknown',
                projected_month_end_amount: null,
                daily_points: forecastDays(null, null),
                exhaustion_day: null,
                exhaustion_date: null,
              }),
            },
          ],
        }}
      />
    )
    expect(screen.getByText('Daily spending detail is unavailable.')).toBeInTheDocument()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
  })
})
function legendValue(label: string) {
  return screen.getByText(label, { selector: '.budget-progress-legend dt' }).nextElementSibling
}
function pointerAtDay(day: number) {
  const chart = screen.getByRole('img')
  vi.spyOn(chart, 'getBoundingClientRect').mockReturnValue({
    x: 0,
    y: 0,
    left: 0,
    top: 0,
    right: 325,
    bottom: 200,
    width: 325,
    height: 200,
    toJSON: () => ({}),
  })
  fireEvent.pointerMove(chart, {
    clientX: ((day - 1) / 30) * 325,
    clientY: 100,
  })
  return chart
}
describe('Linear-style budget progress interaction', () => {
  it('shows the hovered daily increment separately from cumulative spend, dims other bars, and restores totals on leave', () => {
    const category = {
      ...plan.categories[0],
      forecast: forecastFixture({
        ...forecast,
        daily_points: forecastDays(
          [25.75, ...Array(9).fill(8.25)],
          Array.from({ length: 10 }, (_, index) => 25.75 + index * 8.25),
          []
        ),
      }),
    }
    const { container } = render(
      <CategoryBudgetForecast plan={{ ...plan, categories: [category] }} />
    )
    expect(legendValue('Projection')).toHaveTextContent('310 HKD')
    const chart = pointerAtDay(2)
    const tooltip = screen.getByRole('tooltip')
    expect(tooltip).toHaveTextContent('Oct 2')
    expect(within(tooltip).getByLabelText('Daily spend')).toHaveTextContent('8.25 HKD')
    expect(legendValue('Spent')).toHaveTextContent('34 HKD')
    expect(legendValue('Projection')).toHaveTextContent('—')
    expect(container.querySelectorAll('.budget-progress-bar[opacity="0.5"]')).toHaveLength(9)
    fireEvent.pointerLeave(chart)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    expect(legendValue('Spent')).toHaveTextContent('100 HKD')
    expect(legendValue('Projection')).toHaveTextContent('310 HKD')
  })
  it('uses the exact backend forecast series when navigating future dates', () => {
    render(
      <CategoryBudgetForecast
        plan={{
          ...plan,
          categories: [
            {
              ...plan.categories[0],
              forecast: forecastFixture({
                ...forecast,
                daily_rate: 999,
                projected_month_end_amount: 201.67,
                exhaustion_day: null,
                exhaustion_date: null,
                daily_points: forecastDays(
                  Array(10).fill(10),
                  Array.from({ length: 10 }, (_, i) => (i + 1) * 10),
                  [173.42, ...Array(20).fill(201.67)]
                ),
              }),
            },
          ],
        }}
      />
    )
    const chart = screen.getByRole('slider')
    fireEvent.focus(chart)
    fireEvent.keyDown(chart, { key: 'ArrowRight' })
    expect(chart).toHaveAttribute('aria-valuenow', '11')
    expect(legendValue('Projection')).toHaveTextContent('173.42 HKD')
    expect(chart).toHaveAttribute('aria-valuetext', expect.stringContaining('Projected 173.42 HKD'))
    expect(legendValue('Spent')).toHaveTextContent('—')
    expect(
      within(screen.getByRole('tooltip')).getByLabelText('Projected cumulative spend')
    ).toHaveTextContent('173.42 HKD')
    fireEvent.keyDown(chart, { key: 'End' })
    expect(chart).toHaveAttribute('aria-valuetext', expect.stringContaining('Projected 201.67 HKD'))
    fireEvent.keyDown(chart, { key: 'ArrowRight' })
    expect(chart).toHaveAttribute('aria-valuenow', '31')
    fireEvent.keyDown(chart, { key: 'Home' })
    expect(legendValue('Spent')).toHaveTextContent('10 HKD')
    fireEvent.keyDown(chart, { key: 'Escape' })
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  })
  it('uses the server exhaustion marker and distinguishes a forecast milestone from daily hover', () => {
    const { container } = render(
      <CategoryBudgetForecast
        plan={{
          ...plan,
          categories: [
            {
              ...plan.categories[1],
              forecast: forecastFixture({
                ...forecast,
                exhaustion_day: 15.5,
                exhaustion_date: '2026-10-16',
              }),
            },
          ],
        }}
      />
    )
    pointerAtDay(15.5)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Budget runs outOct 16')
    expect(container.querySelector('[data-budget-exhaustion]')).toHaveAttribute(
      'data-budget-exhaustion',
      '2026-10-16'
    )
    expect(screen.getByRole('slider')).toHaveAttribute('aria-valuenow', '16')
  })
  it('keeps Progress expanded and clears a previous category hover on selection', () => {
    render(<CategoryBudgetForecast plan={plan} />)
    expect(screen.getByRole('heading', { name: 'Progress' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Progress' })).not.toBeInTheDocument()
    expect(screen.getByRole('slider')).toBeVisible()
    pointerAtDay(4)
    fireEvent.click(screen.getByRole('button', { name: /Travel/ }))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    expect(legendValue('Budget')).toHaveTextContent('150 HKD')
  })
  it('isolates SVG definitions between charts', () => {
    const { container } = render(
      <>
        <CategoryBudgetForecast plan={plan} />
        <CategoryBudgetForecast plan={plan} />
      </>
    )
    const ids = [...container.querySelectorAll('defs [id]')].map((node) => node.id)
    expect(new Set(ids).size).toBe(ids.length)
  })
  it('shows actual spending without inventing a budget or forecast for an unallocated category', () => {
    render(
      <CategoryBudgetForecast
        plan={{
          ...plan,
          categories: [
            {
              ...plan.categories[0],
              allocated_amount: 0,
              forecast: forecastFixture({
                ...forecast,
                pace_status: 'no_budget',
                has_budget: false,
                projected_month_end_amount: null,
                exhaustion_day: null,
                exhaustion_date: null,
                actual_pct: null,
                projected_utilization_pct: null,
                daily_points: forecastDays(
                  Array(10).fill(10),
                  Array.from({ length: 10 }, (_, i) => (i + 1) * 10),
                  []
                ),
              }),
            },
          ],
        }}
      />
    )
    expect(screen.getByRole('slider')).toBeInTheDocument()
    expect(legendValue('Budget')).toHaveTextContent('—')
    expect(legendValue('Projection')).toHaveTextContent('—')
    expect(legendValue('Spent')).toHaveTextContent('100 HKD')
  })
  it('keeps a zero-spend month finite and shows zero as a known daily amount', () => {
    const { container } = render(
      <CategoryBudgetForecast
        plan={{
          ...plan,
          categories: [
            {
              ...plan.categories[0],
              spent: 0,
              forecast: forecastFixture({
                ...forecast,
                projected_month_end_amount: 0,
                exhaustion_day: null,
                exhaustion_date: null,
                actual_pct: 0,
                daily_points: forecastDays(Array(10).fill(0), Array(10).fill(0), Array(21).fill(0)),
              }),
            },
          ],
        }}
      />
    )
    pointerAtDay(4)
    expect(within(screen.getByRole('tooltip')).getByLabelText('Daily spend')).toHaveTextContent(
      '0 HKD'
    )
    for (const path of container.querySelectorAll('.budget-progress-chart path')) {
      expect(path.getAttribute('d')).not.toMatch(/NaN|Infinity/)
    }
    expect(container.querySelectorAll('.budget-progress-bar')).toHaveLength(0)
  })
  it('keeps future months empty and completed months free of a future curve', () => {
    const { rerender, container } = render(
      <CategoryBudgetForecast
        plan={{
          ...plan,
          categories: [
            {
              ...plan.categories[0],
              forecast: forecastFixture({
                ...forecast,
                period_state: 'future',
                observed_day_count: 0,
                projected_month_end_amount: null,
                exhaustion_day: null,
                exhaustion_date: null,
                daily_points: forecastDays([], [], []),
              }),
            },
          ],
        }}
      />
    )
    expect(screen.getByText('Tracking begins when this month starts.')).toBeInTheDocument()
    expect(screen.queryByRole('slider')).not.toBeInTheDocument()
    rerender(
      <CategoryBudgetForecast
        plan={{
          ...plan,
          as_of_date: '2026-11-01',
          categories: [
            {
              ...plan.categories[0],
              forecast: forecastFixture({
                ...forecast,
                period_state: 'past',
                observed_day_count: 31,
                projected_month_end_amount: 310,
                exhaustion_day: null,
                exhaustion_date: null,
                daily_points: forecastDays(
                  Array(31).fill(10),
                  Array.from({ length: 31 }, (_, i) => (i + 1) * 10),
                  []
                ),
              }),
            },
          ],
        }}
      />
    )
    expect(screen.getByRole('slider')).toBeInTheDocument()
    expect(container.querySelector('path.budget-progress-projected')).toBeNull()
  })
  it('clamps the floating panel at both chart edges using its measured width', () => {
    const measure = vi
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function () {
        const width = this.classList.contains('budget-progress-tooltip') ? 120 : 325
        return {
          x: 0,
          y: 0,
          left: 0,
          top: 0,
          right: width,
          bottom: 200,
          width,
          height: 200,
          toJSON: () => ({}),
        }
      })
    try {
      render(<CategoryBudgetForecast plan={plan} />)
      const chart = screen.getByRole('slider')
      fireEvent.keyDown(chart, { key: 'Home' })
      const first = screen.getByRole('tooltip')
      const firstOffset = Number(first.style.transform.match(/translate\(([-\d.]+)px/)?.[1])
      expect(Number.parseFloat(first.style.left) + firstOffset).toBeCloseTo(-5)
      fireEvent.keyDown(chart, { key: 'End' })
      const last = screen.getByRole('tooltip')
      const lastOffset = Number(last.style.transform.match(/translate\(([-\d.]+)px/)?.[1])
      expect(Number.parseFloat(last.style.left) + lastOffset + 120).toBe(330)
    } finally {
      measure.mockRestore()
    }
  })
})
describe('current-rate projection', () => {
  it('renders the server daily trajectory anchored at the latest actual', () => {
    const { container } = render(
      <CategoryBudgetForecast plan={{ ...plan, categories: [plan.categories[0]] }} />
    )
    const line = container.querySelector('path.budget-progress-projected')
    expect(line).toBeInTheDocument()
    expect(line?.getAttribute('d')?.match(/L/g)).toHaveLength(21)
    expect(container.querySelector('.budget-progress-pending')).not.toBeInTheDocument()
    expect(legendValue('Projection')).toHaveTextContent('310 HKD')
    pointerAtDay(3)
    expect(legendValue('Projection')).toHaveTextContent('—')
    pointerAtDay(20)
    expect(legendValue('Projection')).toHaveTextContent('200 HKD')
    expect(
      within(screen.getByRole('tooltip')).getByLabelText('Projected cumulative spend')
    ).toHaveTextContent('200 HKD')
  })
})
describe('daily budget previews', () => {
  it('keeps the rail preview mounted across dates, reports both amounts, and clears highlighting on exit', async () => {
    const { container } = render(
      <CategoryBudgetForecast plan={{ ...plan, categories: [plan.categories[0]] }} />
    )
    const rail = container.querySelector('.category-forecast-timeline')!
    const first = rail.querySelector('[data-day="1"]')!
    const second = rail.querySelector('[data-day="2"]')!
    fireEvent.pointerEnter(first, { pointerType: 'mouse' })
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    const panel = await screen.findByRole('tooltip')
    expect(panel).toHaveClass('vestry-anchored-preview')
    expect(panel).toHaveTextContent('Oct 1')
    expect(panel).toHaveTextContent('Daily spend10.00 HKD')
    expect(panel).toHaveTextContent('Cumulative spend10.00 HKD')
    fireEvent.pointerEnter(second, { pointerType: 'mouse' })
    expect(screen.getByRole('tooltip')).toBe(panel)
    expect(panel).toHaveTextContent('Oct 2')
    expect(panel).toHaveTextContent('Cumulative spend20.00 HKD')
    expect(rail).toHaveAttribute('data-hovering', 'true')
    expect(second).toHaveAttribute('data-active', 'true')
    expect(first).not.toHaveAttribute('data-active')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    expect(rail).not.toHaveAttribute('data-hovering')
    fireEvent.pointerLeave(rail)
  })
  it('replaces daily bars with monthly spending scoped to the selected category', () => {
    const { container } = render(<CategoryBudgetForecast plan={plan} focusedCategoryId="travel" />)
    expect(screen.getByRole('region', { name: 'Monthly spending' })).toHaveAttribute(
      'data-category-id',
      'travel'
    )
    expect(container.querySelector('.budget-daily-plot')).not.toBeInTheDocument()
  })
})
