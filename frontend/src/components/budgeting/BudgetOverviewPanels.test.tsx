import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useLayoutEffect, useState } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { BudgetOverviewPanels, useBudgetPanelLayout } from './BudgetOverviewPanels'

const spring = vi.hoisted(() => ({ targets: [] as number[], reduced: false }))
vi.mock('motion/react', async () => {
  const actual = await vi.importActual<typeof import('motion/react')>('motion/react')
  return {
    ...actual,
    useReducedMotion: () => spring.reduced,
    // Resolve spring endpoints immediately; jsdom cannot render intermediate layout.
    useSpring: () => {
      const value = actual.useMotionValue(0)
      const set = value.set.bind(value)
      value.set = (target) => {
        spring.targets.push(target)
        set(target)
      }
      return value
    },
  }
})

let baseline = 400
let width = 1000
const observers: { callback: ResizeObserverCallback; nodes: Set<Element> }[] = []

function Content() {
  const layout = useBudgetPanelLayout()!
  const [expanded, setExpanded] = useState(false)
  useLayoutEffect(() => {
    layout.reportContent({ fullHeight: 300, expanded })
  }, [expanded, layout.reportContent])
  return (
    <>
      <section data-history>
        <div data-budget-panel-static>History header</div>
        <figure style={{ minHeight: 208 }} />
      </section>
      <section data-pace>
        <div data-budget-panel-static>Monthly pace</div>
        <button type="button" onClick={() => setExpanded((value) => !value)}>
          Toggle
        </button>
        <div data-budget-insight-body />
        <div data-budget-panel-static data-budget-insight-footer>
          Updated
        </div>
        <output>{layout.collapsedBodyHeight}</output>
      </section>
    </>
  )
}

beforeEach(() => {
  spring.targets.length = 0
  spring.reduced = false
  observers.length = 0
  baseline = 400
  width = 1000
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
  )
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
      unobserve(node: Element) {
        this.nodes.delete(node)
      }
      disconnect() {
        this.nodes.clear()
      }
    }
  )
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function () {
    const row = this.closest('[data-history], [data-pace]')?.parentElement ?? this
    const rowHeight = Number.parseFloat(row.style.height) || baseline
    const height = this.matches('figure')
      ? rowHeight - baseline + 208
      : this.hasAttribute('data-budget-insight-body')
        ? rowHeight - 280
        : rowHeight
    return { x: 0, y: 0, width, height, top: 0, left: 0, right: width, bottom: height, toJSON() {} }
  })
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function resize(node: Element) {
  for (const observer of observers) {
    if (!observer.nodes.has(node)) continue
    observer.callback(
      [{ target: node, contentRect: { width } } as ResizeObserverEntry],
      {} as ResizeObserver
    )
  }
}

it('returns to the original collapsed baseline after repeated expand/collapse', async () => {
  const { container } = render(
    <BudgetOverviewPanels>
      <Content />
    </BudgetOverviewPanels>
  )
  const row = container.firstElementChild as HTMLElement
  act(() => resize(row))
  await waitFor(() => expect(row.style.height).toBe('400px'))
  expect(screen.getByRole('status').textContent).toBe('120')
  for (let index = 0; index < 4; index++) {
    fireEvent.click(screen.getByRole('button', { name: 'Toggle' }))
    expect(spring.targets.at(-1)).toBe(580)
    fireEvent.click(screen.getByRole('button', { name: 'Toggle' }))
    expect(spring.targets.at(-1)).toBe(400)
  }
  expect(row.style.width).toBe('')
  expect(row.style.transform).toBe('')
  expect(screen.getByRole('status').textContent).toBe('120')
})

it('ignores animation height notifications but remeasures real width/wrapping changes', async () => {
  const { container } = render(
    <BudgetOverviewPanels>
      <Content />
    </BudgetOverviewPanels>
  )
  const row = container.firstElementChild as HTMLElement
  act(() => resize(row))
  await waitFor(() => expect(row.style.height).toBe('400px'))
  const reads = vi.mocked(HTMLElement.prototype.getBoundingClientRect)
  reads.mockClear()
  act(() => {
    resize(row)
    resize(row.querySelector('figure')!)
  })
  expect(reads).not.toHaveBeenCalled()

  width = 900
  baseline = 440
  act(() => resize(row))
  expect(reads).toHaveBeenCalled()
  expect(spring.targets.at(-1)).toBe(440)
  expect(screen.getByRole('status').textContent).toBe('160')
})

it('keeps reduced-motion expansion immediate with the same endpoints', async () => {
  spring.reduced = true
  const { container } = render(<BudgetOverviewPanels><Content /></BudgetOverviewPanels>)
  const row = container.firstElementChild as HTMLElement
  act(() => resize(row))
  await waitFor(() => expect(row.style.height).toBe('400px'))
  fireEvent.click(screen.getByRole('button', { name: 'Toggle' }))
  await waitFor(() => expect(row.style.height).toBe('580px'))
  fireEvent.click(screen.getByRole('button', { name: 'Toggle' }))
  await waitFor(() => expect(row.style.height).toBe('400px'))
  expect(spring.targets).toEqual([])
})
