import { act, cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { VestryDataTable } from './VestryDataTable'

let tableTop = 200
let tableHeight = 500
let headerHeight = 40
let resize: () => void
const disconnect = vi.fn()

beforeEach(() => {
  vi.useFakeTimers()
  tableTop = 200
  tableHeight = 500
  headerHeight = 40
  disconnect.mockClear()
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: () => void) {
        resize = callback
      }
      observe() {}
      disconnect = disconnect
    }
  )
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
    this: HTMLElement
  ) {
    const offset = Number.parseFloat(
      this.closest<HTMLElement>('.vestry-data-table-shell')?.style.getPropertyValue(
        '--vestry-table-header-offset'
      ) || '0'
    )
    if (this.tagName === 'TABLE') return new DOMRect(0, tableTop, 800, tableHeight)
    if (this.tagName === 'THEAD') return new DOMRect(0, tableTop + offset, 800, headerHeight)
    return new DOMRect(0, 100, 600, 600)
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
  const scroll = () =>
    act(() => {
      fireEvent.scroll(viewport)
      vi.advanceTimersByTime(20)
    })
  const offset = () =>
    Number.parseFloat(shell.style.getPropertyValue('--vestry-table-header-offset') || '0')
  return { ...view, shell, viewport, scroll, offset }
}

it('pins the original header to the outer viewport and releases at the table bottom', () => {
  const view = mount()
  const header = view.getAllByRole('columnheader')[0]
  expect(view.offset()).toBe(0)
  tableTop = 60
  view.scroll()
  expect(view.offset()).toBe(40)
  // The previous transform must not feed back into the next measurement.
  view.scroll()
  expect(view.offset()).toBe(40)
  tableTop = -380
  view.scroll()
  expect(view.offset()).toBe(460)
  expect(view.getAllByRole('columnheader')[0]).toBe(header)
  tableTop = 200
  view.scroll()
  expect(view.offset()).toBe(0)
})

it('retains horizontal scrolling without duplicating header cells', () => {
  const view = mount()
  tableTop = 40
  view.scroll()
  view.shell.scrollLeft = 120
  fireEvent.scroll(view.shell)
  expect(view.shell.scrollLeft).toBe(120)
  expect(view.offset()).toBe(60)
  expect(view.getAllByRole('columnheader')).toHaveLength(2)
})

it('recomputes bounds after streamed rows or header sizing change', () => {
  const view = mount()
  tableTop = -380
  view.scroll()
  expect(view.offset()).toBe(460)
  tableHeight = 600
  act(() => {
    resize()
    vi.advanceTimersByTime(20)
  })
  expect(view.offset()).toBe(480)
  tableHeight = 500
  headerHeight = 60
  act(() => {
    resize()
    vi.advanceTimersByTime(20)
  })
  expect(view.offset()).toBe(440)
})

it('disconnects observers and pending scroll work on unmount', () => {
  const view = mount()
  fireEvent.scroll(view.viewport)
  view.unmount()
  expect(disconnect).toHaveBeenCalledOnce()
  expect(view.shell).not.toHaveAttribute('data-sticky-scroll-owner')
  expect(vi.getTimerCount()).toBe(0)
})

it('leaves ordinary non-sticky data tables unmanaged', () => {
  const view = mount(false)
  expect(view.shell).not.toHaveAttribute('data-sticky-scroll-owner')
  tableTop = 0
  view.scroll()
  expect(view.offset()).toBe(0)
})
