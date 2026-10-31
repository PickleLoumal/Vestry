import { Profiler } from 'react'
import { mkdirSync, writeFileSync } from 'node:fs'
import { act, render } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { DailyPaceChart } from './daily-pace-chart'
import { BudgetSpendingChart } from '../budgeting/BudgetSpendingChart'

it('profiles height-only notifications using the real spending chart', async () => {
  const pathLength = vi.fn(() => 100)
  const previousLength = Object.getOwnPropertyDescriptor(SVGElement.prototype, 'getTotalLength')
  Object.defineProperty(SVGElement.prototype, 'getTotalLength', { configurable: true, value: pathLength })
  const observers: { callback: ResizeObserverCallback; node?: Element }[] = []
  vi.stubGlobal('ResizeObserver', class {
    entry: typeof observers[number]
    constructor(callback: ResizeObserverCallback) {
      this.entry = { callback }
      observers.push(this.entry)
    }
    observe(node: Element) { this.entry.node = node }
    disconnect() { this.entry.node = undefined }
    unobserve() {}
  })
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(() => ({
    width: 800, height: 208, x: 0, y: 0, top: 0, left: 0, right: 800, bottom: 208,
    toJSON() {},
  }))
  const durations: number[] = []
  const dateFormatter = vi.fn((month: string) => new Intl.DateTimeFormat('en-US', { month: 'short', timeZone: 'UTC' }).format(new Date(`${month}-01T00:00:00Z`)))
  const dateLabel = vi.fn((month: string) => `${dateFormatter(month)} ${month.slice(0, 4)}`)
  const data = Array.from({ length: 12 }, (_, index) => ({
    currency: 'HKD',
    date: new Date(Date.UTC(2026, 3 + index, 1)).toISOString().slice(0, 7),
    actual: index <= 6 ? 10000 + index * 2000 : null,
    comparable: index < 6 ? 8000 + index * 1500 : null,
    projected: index >= 6 ? 18000 : null,
  }))
  const native = process.env.PROBE_NATIVE === '1'
  const view = render(
    <Profiler id="spending-chart" onRender={(_, __, duration) => durations.push(duration)}>
      {native ? <BudgetSpendingChart data={data} today="2026-10" pace={18000} dateFormatter={dateFormatter} dateLabel={dateLabel} onSelectDate={() => {}} tooltip={<div />} /> : <DailyPaceChart data={data} actualKey="actual" projectedKey="projected"
        comparisonKey="comparable" appearance="activity" today="2026-10"
        pace={18000} blueToday showDateAxis allDateTicks onSelectDate={() => {}}
        dateFormatter={dateFormatter} dateLabel={dateLabel}
        tooltip={<div />} />}
    </Profiler>
  )
  const observer = observers.find(({ node }) => node?.matches('.recharts-responsive-container, [data-budget-spending-chart]'))!
  expect(observer).toBeDefined()
  const notify = async (height: number) => act(async () => {
    observer.callback([{ target: observer.node, contentRect: { width: 800, height } } as ResizeObserverEntry], {} as ResizeObserver)
  })
  await notify(208)
  const results = []
  const geometry = []
  for (const changeHeight of [false, true, false, true, false, true, false, true]) {
    await notify(208)
    durations.length = 0
    pathLength.mockClear()
    dateFormatter.mockClear()
    dateLabel.mockClear()
    const originalBars = [...view.container.querySelectorAll('.recharts-bar-rectangle, [data-spending-bar]')]
    const button = view.container.querySelector<SVGElement>('[role="button"]')!
    button.focus()
    const start = performance.now()
    for (let index = 1; index <= 24; index++) {
      await notify(changeHeight ? 208 + index * 8 : 208)
      if (changeHeight && [1, 12, 24].includes(index)) {
        geometry.push({ height: 208 + index * 8,
          bars: [...view.container.querySelectorAll('.recharts-bar-rectangle path')].map(node =>
            Object.fromEntries(['x', 'y', 'width', 'height', 'd', 'fill', 'fill-opacity'].map(key => [key, node.getAttribute(key)]))),
          ticks: [...view.container.querySelectorAll('.recharts-xAxis text')].map(node => ({ text: node.textContent, x: node.getAttribute('x'), y: node.getAttribute('y'), dy: node.getAttribute('dy') })),
          reference: view.container.querySelector('.recharts-reference-line')?.outerHTML,
        })
      }
    }
    results.push({ heightChanges: changeHeight, notifications: 24, commits: durations.length,
      elapsedMs: Number((performance.now() - start).toFixed(2)),
      pathLengthReads: pathLength.mock.calls.length,
      dateFormats: dateFormatter.mock.calls.length, dateLabels: dateLabel.mock.calls.length,
      reusedBars: originalBars.filter(node => view.container.contains(node)).length,
      totalBars: originalBars.length, focusRetained: document.activeElement === button,
      renderMs: Number(durations.reduce((sum, value) => sum + value, 0).toFixed(2)),
      maxCommitMs: Number(Math.max(0, ...durations).toFixed(2)) })
  }
  mkdirSync('../artifacts/budget-insight-expand-20261022', { recursive: true })
  writeFileSync(`../artifacts/budget-insight-expand-20261022/${process.env.PROBE_LABEL ?? 'measured'}.json`, JSON.stringify({ results, geometry }, null, 2))
  view.unmount()
  if (previousLength) Object.defineProperty(SVGElement.prototype, 'getTotalLength', previousLength)
  else Reflect.deleteProperty(SVGElement.prototype, 'getTotalLength')
  vi.unstubAllGlobals()
})
