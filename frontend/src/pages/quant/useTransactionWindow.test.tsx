import { act, render } from '@testing-library/react'
import { Profiler, useRef } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useTransactionWindow } from './useTransactionWindow'

const resizeCallbacks = new Set<ResizeObserverCallback>()
const frames = new Map<number, FrameRequestCallback>()
let frameId = 0
let listTop = 0
function Fixture() {
  const ref = useRef<HTMLUListElement>(null)
  const { start, end } = useTransactionWindow(ref, 500, undefined)
  return (
    <main data-overview-scroll>
      <div data-testid="day" data-expanded="true">
        <div data-expanded="true">
          <ul ref={ref} data-start={start} data-end={end} />
        </div>
      </div>
    </main>
  )
}
async function flushMutations() {
  await act(async () => {
    await Promise.resolve()
  })
}
function flushFrame() {
  act(() => {
    const callbacks = Array.from(frames.values())
    frames.clear()
    for (const callback of callbacks) callback(performance.now())
  })
}
beforeEach(() => {
  frames.clear()
  resizeCallbacks.clear()
  frameId = 0
  listTop = 0
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    frames.set(++frameId, callback)
    return frameId
  })
  vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id))
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(private callback: ResizeObserverCallback) {
        resizeCallbacks.add(callback)
      }
      observe() {}
      disconnect() {
        resizeCallbacks.delete(this.callback)
      }
      unobserve() {}
    }
  )
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
    this: HTMLElement
  ) {
    const top = this.tagName === 'UL' ? listTop : 0
    const height = this.tagName === 'UL' ? 22000 : 352
    return {
      top,
      bottom: top + height,
      height,
      left: 0,
      right: 1000,
      width: 1000,
      x: 0,
      y: top,
      toJSON: () => ({}),
    }
  })
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('retained transaction virtualization', () => {
  it('does not commit the retained list when page resizes leave its range unchanged', () => {
    const commit = vi.fn()
    render(
      <Profiler id="window" onRender={commit}>
        <Fixture />
      </Profiler>
    )
    const initial = commit.mock.calls.length
    for (let i = 0; i < 12; i++) {
      for (const callback of resizeCallbacks) callback([], {} as ResizeObserver)
      flushFrame()
    }
    expect(commit).toHaveBeenCalledTimes(initial)
  })

  it('refreshes the visible range when an outer day reopens, despite the inner Show more disclosure', async () => {
    const view = render(<Fixture />)
    const day = view.getByTestId('day')
    const list = view.container.querySelector('ul')!
    expect(list).toHaveAttribute('data-start', '0')
    day.setAttribute('inert', '')
    day.setAttribute('data-expanded', 'false')
    await flushMutations()
    listTop = -492 * 44
    day.removeAttribute('inert')
    day.setAttribute('data-expanded', 'true')
    await flushMutations()
    flushFrame()
    expect(list).toHaveAttribute('data-end', '500')
    expect(Number(list.dataset.start)).toBeGreaterThan(480)
  })

  it('does not schedule geometry work for retained hidden days on each page resize frame', async () => {
    const view = render(<Fixture />)
    const day = view.getByTestId('day')
    day.setAttribute('inert', '')
    day.setAttribute('data-expanded', 'false')
    await flushMutations()
    frames.clear()
    for (let i = 0; i < 12; i++) {
      for (const callback of resizeCallbacks) callback([], {} as ResizeObserver)
      expect(frames.size).toBe(0)
    }
  })
})
