import { DailyPaceChart } from '@/components/charts/daily-pace-chart'
import type { SpendingForecastPoint } from '@/shared/api/generated/model'
import { point } from '@/test/fixtures/spendingForecast'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { Profiler } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { BudgetSpendingChart as ServerSpendingChart } from './BudgetSpendingChart'
type BudgetSpendingRow = {
  date: string
  actual: number | null
  comparable: number | null
  projected: number | null
  currency: string
}
function BudgetSpendingChart(
  props: Omit<React.ComponentProps<typeof ServerSpendingChart>, 'data'> & {
    data: BudgetSpendingRow[]
  }
) {
  return (
    <ServerSpendingChart
      {...props}
      data={props.data.map((row) =>
        point(row.date, {
          actual_spend: row.actual,
          forecast_total_spend:
            row.date < props.today
              ? row.actual
              : row.date > props.today
                ? row.projected
                : row.actual != null && row.projected != null
                  ? row.actual + row.projected
                  : null,
          period_state:
            row.date < props.today ? 'complete' : row.date > props.today ? 'future' : 'current',
          comparable_spend:
            row.date === props.today ? row.actual : row.date < props.today ? row.comparable : null,
        })
      )}
    />
  )
}
const observers: {
  callback: ResizeObserverCallback
  nodes: Set<Element>
}[] = []
let width = 800
let height = 208
beforeEach(() => {
  width = 800
  height = 208
  observers.length = 0
  vi.stubGlobal(
    'ResizeObserver',
    class {
      nodes = new Set<Element>()
      constructor(callback: ResizeObserverCallback) {
        observers.push({ callback, nodes: this.nodes })
      }
      observe(node: Element) {
        this.nodes.add(node)
      }
      disconnect() {
        this.nodes.clear()
      }
      unobserve(node: Element) {
        this.nodes.delete(node)
      }
    }
  )
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function () {
    const tooltip = this.hasAttribute('tabindex') && this.tabIndex === -1
    const w = tooltip ? 160 : width
    const h = tooltip ? 60 : height
    return {
      width: w,
      height: h,
      x: 0,
      y: 0,
      top: 0,
      left: 0,
      right: w,
      bottom: h,
      toJSON() {},
    }
  })
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(() => width)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(() => height)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
async function resize(container: HTMLElement, nextHeight: number, nextWidth = width) {
  height = nextHeight
  width = nextWidth
  await act(async () => {
    for (const observer of observers)
      for (const node of observer.nodes) {
        if (
          container.contains(node) &&
          node.matches('.recharts-responsive-container, [data-budget-spending-chart]')
        ) {
          observer.callback(
            [
              {
                target: node,
                contentRect: { width, height },
              } as ResizeObserverEntry,
            ],
            {} as ResizeObserver
          )
        }
      }
  })
}
const data: BudgetSpendingRow[] = Array.from({ length: 12 }, (_, index) => ({
  date: new Date(Date.UTC(2026, 3 + index, 1)).toISOString().slice(0, 7),
  actual: index <= 6 ? 10000 + index * 2000 : null,
  comparable: index < 6 ? 8000 + index * 1500 : null,
  projected: index >= 6 ? 18000 : null,
  currency: 'HKD',
}))
function ProbeTooltip({
  active,
  payload,
}: {
  active?: boolean
  payload?: {
    payload: BudgetSpendingRow | SpendingForecastPoint
  }[]
}) {
  return active && payload?.[0] ? (
    <output>
      {'month' in payload[0].payload ? payload[0].payload.month : payload[0].payload.date}:{' '}
      {'actual_spend' in payload[0].payload
        ? payload[0].payload.actual_spend
        : payload[0].payload.actual}
    </output>
  ) : null
}
const props = {
  data,
  today: '2026-10',
  pace: 18000,
  tooltip: <ProbeTooltip />,
  dateFormatter: (date: string) => date.slice(5),
  dateLabel: (date: string) => date,
}
function numeric(node: Element, key: string) {
  return Number(node.getAttribute(key))
}
function compareGeometry(reference: HTMLElement, current: HTMLElement) {
  const oldBars = [...reference.querySelectorAll('.recharts-bar-rectangle path')]
  const newBars = [...current.querySelectorAll('[data-spending-bar]')]
  expect(newBars.length).toBe(oldBars.length)
  oldBars.forEach((old, index) => {
    const next = newBars[index]
    expect(numeric(next, 'x')).toBeCloseTo(numeric(old, 'x'), 3)
    expect(numeric(next, 'width')).toBeCloseTo(numeric(old, 'width'), 3)
    const oldHeight = numeric(old, 'height')
    expect(numeric(next, 'height')).toBeCloseTo(Math.abs(oldHeight), 3)
    expect(numeric(next, 'y')).toBeCloseTo(numeric(old, 'y') + Math.min(0, oldHeight), 3)
    expect(numeric(next, 'rx')).toBeCloseTo(
      Math.min(6, Math.abs(oldHeight) / 2, numeric(old, 'width') / 2),
      3
    )
    const normalize = (fill: string | null) =>
      fill?.replace(/url\(#.*today.*\)/, 'today').replace(/url\(#.*comparison.*\)/, 'comparison')
    expect(normalize(next.getAttribute('fill'))).toBe(normalize(old.getAttribute('fill')))
    expect(next.getAttribute('fill-opacity') ?? '1').toBe(old.getAttribute('fill-opacity') ?? '1')
  })
  const oldTexts = [...reference.querySelectorAll('text')]
  const newTexts = [...current.querySelectorAll('text')]
  expect(newTexts.length).toBe(oldTexts.length)
  for (const old of oldTexts) {
    const next = newTexts.find((node) => node.textContent === old.textContent)
    expect(next).toBeDefined()
    if (!next) continue
    for (const attribute of ['x', 'y'])
      expect(numeric(next, attribute)).toBeCloseTo(numeric(old, attribute), 3)
    expect(next.getAttribute('font-size')).toBe(old.getAttribute('font-size'))
    expect(next.getAttribute('fill')).toBe(old.getAttribute('fill'))
  }
  const oldLine = reference.querySelector('.recharts-reference-line-line')
  const newLine = current.querySelector('[data-spending-average]')
  expect(Boolean(newLine)).toBe(Boolean(oldLine))
  if (oldLine && newLine)
    for (const key of ['x1', 'x2', 'y1', 'y2', 'stroke-width', 'stroke-opacity']) {
      expect(numeric(newLine, key)).toBeCloseTo(numeric(oldLine, key), 3)
    }
}
it.each(['normal', 'zero', 'negative', 'missing', 'tiny'] as const)(
  'matches the previous chart geometry through resize and reversal: %s',
  async (kind) => {
    const rows =
      kind === 'normal'
        ? data
        : data.map((row, index) => ({
            ...row,
            actual:
              kind === 'missing'
                ? null
                : kind === 'zero'
                  ? 0
                  : kind === 'negative'
                    ? -index * 300
                    : index === 0
                      ? 0.01
                      : row.actual,
            comparable: kind === 'zero' ? 0 : kind === 'missing' ? null : row.comparable,
            projected:
              kind === 'missing' || kind === 'negative'
                ? null
                : kind === 'zero'
                  ? 0
                  : row.projected,
          }))
    const reference = render(
      <DailyPaceChart
        {...props}
        data={rows}
        actualKey="actual"
        projectedKey="projected"
        comparisonKey="comparable"
        appearance="activity"
        blueToday
        showDateAxis
        allDateTicks
        onSelectDate={() => {}}
      />
    )
    const current = render(<BudgetSpendingChart {...props} data={rows} onSelectDate={() => {}} />)
    for (const [nextWidth, nextHeight] of [
      [800, 208],
      [800, 216],
      [800, 304],
      [800, 240],
      [800, 400],
      [800, 208],
      [520.5, 304.4],
      [360, 208],
    ]) {
      await resize(reference.container, nextHeight, nextWidth)
      await resize(current.container, nextHeight, nextWidth)
      compareGeometry(reference.container, current.container)
    }
  }
)
it('performs no React commits or label formatting for height frames and preserves selection and focus', async () => {
  const commits = vi.fn()
  const dateFormatter = vi.fn(props.dateFormatter)
  const dateLabel = vi.fn(props.dateLabel)
  const onSelectDate = vi.fn()
  const view = render(
    <Profiler id="chart" onRender={commits}>
      <BudgetSpendingChart {...props} {...{ dateFormatter, dateLabel, onSelectDate }} />
    </Profiler>
  )
  const nodes = [...view.container.querySelectorAll('[data-spending-bar]')]
  const button = screen.getAllByRole('button', { name: 'Select 2026-04' })[0]
  await act(async () => button.focus())
  commits.mockClear()
  dateFormatter.mockClear()
  dateLabel.mockClear()
  vi.mocked(HTMLElement.prototype.getBoundingClientRect).mockClear()
  for (let index = 1; index <= 24; index++) await resize(view.container, 208 + index * 8)
  expect(commits).not.toHaveBeenCalled()
  expect(dateFormatter).not.toHaveBeenCalled()
  expect(dateLabel).not.toHaveBeenCalled()
  expect(HTMLElement.prototype.getBoundingClientRect).not.toHaveBeenCalled()
  expect([...view.container.querySelectorAll('[data-spending-bar]')]).toEqual(nodes)
  expect(button).toHaveFocus()
  fireEvent.click(button)
  fireEvent.keyDown(button, { key: 'Enter' })
  fireEvent.keyDown(button, { key: ' ' })
  expect(onSelectDate.mock.calls).toEqual([['2026-04'], ['2026-04'], ['2026-04']])
  await resize(view.container, 208, 500)
  expect(commits).toHaveBeenCalled()
})
it('matches the previous tooltip and cursor placement at chart edges and after expanding', async () => {
  const reference = render(
    <DailyPaceChart
      {...props}
      actualKey="actual"
      projectedKey="projected"
      comparisonKey="comparable"
      appearance="activity"
      blueToday
      showDateAxis
      allDateTicks
      onSelectDate={() => {}}
    />
  )
  const current = render(<BudgetSpendingChart {...props} onSelectDate={() => {}} />)
  for (const nextHeight of [208, 400]) {
    await resize(reference.container, nextHeight)
    await resize(current.container, nextHeight)
    const oldChart = reference.container.querySelector('.recharts-wrapper')
    const newChart = current.container.querySelector('[data-budget-spending-chart]')
    if (!oldChart || !newChart) throw new Error('Chart missing')
    for (const [clientX, clientY, expectedDate] of [
      [20, 25, '2026-04'],
      [100, 80, '2026-05'],
      [790, nextHeight - 34, '2027-03'],
    ] as const) {
      fireEvent.mouseMove(oldChart, { clientX, clientY })
      fireEvent.mouseMove(newChart, { clientX, clientY })
      // Recharts processes mousemove on the next animation frame. Visibility
      // alone can still describe the previous pointer position.
      await waitFor(() =>
        expect(within(reference.container).getByRole('status')).toHaveTextContent(expectedDate)
      )
      const oldTooltip = reference.container.querySelector<HTMLElement>('.recharts-tooltip-wrapper')
      const newTooltip = within(current.container).getByRole('status').parentElement
      expect(newTooltip?.textContent).toBe(oldTooltip?.textContent)
      const coordinates = (transform: string | undefined) =>
        [...(transform ?? '').matchAll(/(-?[\d.]+)px/g)].map((match) => Number(match[1]))
      const oldPosition = coordinates(oldTooltip?.style.transform)
      const newPosition = coordinates(newTooltip?.style.transform)
      expect(oldPosition).toHaveLength(2)
      expect(newPosition).toHaveLength(2)
      oldPosition.forEach((value, index) => expect(newPosition[index]).toBeCloseTo(value, 6))
      const oldCursor = reference.container.querySelector('.recharts-tooltip-cursor')
      const newCursor = current.container.querySelector('[data-spending-cursor]')
      if (!oldCursor || !newCursor) throw new Error('Cursor missing')
      for (const attribute of ['x', 'y', 'width', 'height'])
        expect(numeric(newCursor, attribute)).toBeCloseTo(numeric(oldCursor, attribute), 3)
    }
  }
})
it('preserves hover, keyboard tooltip navigation, dismissal and fresh data after resizing', async () => {
  const view = render(<BudgetSpendingChart {...props} onSelectDate={() => {}} />)
  await resize(view.container, 400)
  const chart = view.container.querySelector<HTMLElement>('[data-budget-spending-chart]')
  if (!chart) throw new Error('Chart missing')
  fireEvent.mouseMove(chart, { clientX: 20, clientY: 80 })
  expect(screen.getByRole('status')).toHaveTextContent('2026-04: 10000')
  fireEvent.keyDown(chart, { key: 'Escape' })
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
  fireEvent.mouseMove(chart, { clientX: 90, clientY: 80 })
  expect(screen.getByRole('status')).toHaveTextContent('2026-05: 12000')
  const application = within(view.container).getByRole('application')
  fireEvent.focus(application)
  fireEvent.keyDown(application, { key: 'ArrowRight' })
  expect(screen.getByRole('status')).toHaveTextContent('2026-05: 12000')
  const rows = data.map((row, index) => (index === 1 ? { ...row, actual: 15001 } : row))
  view.rerender(<BudgetSpendingChart {...props} data={rows} onSelectDate={() => {}} />)
  expect(screen.getByRole('status')).toHaveTextContent('2026-05: 15001')
  fireEvent.mouseLeave(chart)
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
})
it('moves the tooltip without rewriting unchanged chart geometry', () => {
  const view = render(<BudgetSpendingChart {...props} />)
  const chart = view.container.querySelector('[data-budget-spending-chart]')
  if (!chart) throw new Error('Chart missing')
  fireEvent.mouseMove(chart, { clientX: 100, clientY: 60 })
  const geometry = [
    ...view.container.querySelectorAll(
      '[data-spending-bar], [data-spending-tick], [data-spending-average], [data-spending-average-label], [data-spending-surface]'
    ),
  ]
  const writes = geometry.map((node) => vi.spyOn(node, 'setAttribute'))
  const tooltip = within(view.container).getByRole('status').parentElement
  if (!tooltip) throw new Error('Tooltip missing')
  const before = tooltip.style.transform
  for (const clientY of [65, 70, 75, 80]) fireEvent.mouseMove(chart, { clientX: 100, clientY })
  expect(tooltip.style.transform).not.toBe(before)
  expect(tooltip).toHaveTextContent('2026-05: 12000')
  for (const write of writes) expect(write).not.toHaveBeenCalled()
  fireEvent.mouseMove(chart, { clientX: 180, clientY: 80 })
  expect(tooltip).toHaveTextContent('2026-07: 16000')
  for (const write of writes) expect(write).not.toHaveBeenCalled()
})
