import { act, cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { VestryDataTable } from './VestryDataTable'

let tableTop = 200
let tableHeight = 500
let headerHeight = 40
let headerInset = 0
let resize: () => void
const disconnect = vi.fn()

beforeEach(() => {
  vi.useFakeTimers()
  tableTop = 200
  tableHeight = 500
  headerHeight = 40
  headerInset = 0
  disconnect.mockClear()
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: () => void) {
        resize = callback
      }
      observe() {}
      unobserve() {}
      disconnect = disconnect
    }
  )
  vi.spyOn(HTMLElement.prototype, 'offsetTop', 'get').mockImplementation(function (
    this: HTMLElement
  ) {
    return this.tagName === 'THEAD' ? headerInset : 0
  })
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
    this: HTMLElement
  ) {
    if (this.tagName === 'TABLE') return new DOMRect(0, tableTop, 800, tableHeight)
    if (this.tagName === 'THEAD') return new DOMRect(0, 999, 800, headerHeight)
    return new DOMRect(0, tableTop - 1, 600, tableHeight + 2)
  })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

function mount(stickyChatHeader = true) {
  const view = render(
    <div data-testid="viewport" style={{ overflowY: 'auto' }}>
      <div>
        <VestryDataTable stickyChatHeader={stickyChatHeader} className="vestry-answer-table">
          <thead>
            <tr>
              <th>Category</th>
              <th>Amount</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Travel</td>
              <td>100 HKD</td>
            </tr>
          </tbody>
        </VestryDataTable>
      </div>
    </div>
  )
  const shell = view.getByRole('table').parentElement as HTMLDivElement
  const viewport = view.getByTestId('viewport')
  const bounds = () =>
    ['start', 'end', 'travel'].map((key) =>
      Number.parseFloat(shell.style.getPropertyValue(`--vestry-table-pin-${key}`))
    )
  return { ...view, shell, viewport, bounds }
}

it('defines a pin range from the natural header origin to the last body row', () => {
  const view = mount()
  expect(view.bounds()).toEqual([1, 461, 460])
  headerInset = 24
  act(() => resize())
  expect(view.bounds()).toEqual([25, 461, 436])
})

it('does no JS measurement or style writes while scrolling either axis', () => {
  const view = mount()
  const measure = vi.spyOn(view.getByRole('table'), 'getBoundingClientRect').mockClear()
  const write = vi.spyOn(view.shell.style, 'setProperty')
  for (const top of [60, -380, -500, 200]) {
    tableTop = top
    fireEvent.scroll(view.viewport)
    act(() => vi.advanceTimersByTime(20))
  }
  view.shell.scrollLeft = 120
  fireEvent.scroll(view.shell)
  expect(measure).not.toHaveBeenCalled()
  expect(write).not.toHaveBeenCalled()
  expect(view.shell.scrollLeft).toBe(120)
  expect(view.getAllByRole('columnheader')).toHaveLength(2)
})

it('updates bounds for streamed rows and header wrapping independently of scroll position', () => {
  const view = mount()
  tableTop = -380
  tableHeight = 600
  act(() => resize())
  expect(view.bounds()).toEqual([1, 561, 560])
  headerHeight = 60
  act(() => resize())
  expect(view.bounds()).toEqual([1, 541, 540])
})

it('has no header travel for a header-only table', () => {
  tableHeight = headerHeight
  expect(mount().bounds()).toEqual([1, 1, 0])
})

it('disconnects size observation and removes geometry on unmount', () => {
  const view = mount()
  view.unmount()
  expect(disconnect).toHaveBeenCalledOnce()
  expect(view.shell.style.length).toBe(0)
  expect(vi.getTimerCount()).toBe(0)
})

it('leaves ordinary tables unmanaged', () => {
  expect(mount(false).shell.style.length).toBe(0)
})
