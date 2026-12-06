import { act, cleanup, fireEvent, render } from '@testing-library/react'
import { useCallback } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ChatTranscriptViewport,
  ChatViewportRow,
  type ChatVirtualEntry,
  ChatVirtualTranscript,
  transcriptRange,
} from '../ChatTranscriptViewport'

let resize: ResizeObserverCallback
const box = (top = 0, height = 600) => ({
  x: 0,
  y: top,
  top,
  bottom: top + height,
  left: 0,
  right: 800,
  width: 800,
  height,
  toJSON: () => ({}),
})

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: ResizeObserverCallback) {
        resize = callback
      }
      observe() {}
      unobserve() {}
      disconnect() {}
    }
  )
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
    this: HTMLElement
  ) {
    const scroll = this.closest('[data-scroll]') as HTMLElement | null
    if (this.hasAttribute('data-scroll')) return box()
    return box(Number(scroll?.dataset.contentOffset ?? 0) - (scroll?.scrollTop ?? 0), 240)
  })
})
afterEach(() => {
  cleanup()
  window.getSelection()?.removeAllRanges()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const entries = (count: number, offset = 0): ChatVirtualEntry[] =>
  Array.from({ length: count }, (_, i) => ({ id: i + offset, turnId: i + offset }))

function Transcript({
  viewport,
  rows,
  interactive = false,
  headerHeight = 0,
}: {
  viewport: ChatTranscriptViewport
  rows: ChatVirtualEntry[]
  interactive?: boolean
  headerHeight?: number
}) {
  const messageRole = 'user'
  const attach = useCallback(
    (node: HTMLDivElement | null) => {
      if (node) {
        Object.defineProperty(node, 'clientHeight', { value: 600, configurable: true })
        Object.defineProperty(node, 'clientWidth', { value: 800, configurable: true })
      }
      viewport.attach(node)
    },
    [viewport]
  )
  return (
    <div data-scroll data-content-offset={headerHeight} ref={attach}>
      <ChatVirtualTranscript
        viewport={viewport}
        entries={rows}
        renderRow={(entry) => (
          <ChatViewportRow
            viewport={viewport}
            messageId={entry.id}
            turnId={entry.turnId}
            role={messageRole}
            retained={entry.retained ?? false}
          >
            <span>Message {entry.id}</span>
            {interactive && <input aria-label={`input-${entry.id}`} />}
          </ChatViewportRow>
        )}
      />
    </div>
  )
}

function scrollTo(scroll: HTMLElement, top: number) {
  act(() => {
    scroll.scrollTop = top
    fireEvent.scroll(scroll)
    vi.runOnlyPendingTimers()
  })
}

function mounted(root: HTMLElement) {
  return [...root.querySelectorAll<HTMLElement>('[data-chat-message-id]')].map((node) =>
    Number(node.dataset.chatMessageId)
  )
}

describe('measured transcript window', () => {
  it('binary searches exact row edges and oversize final positions', () => {
    const offsets = [0, 100, 300, 350]
    const heights = [100, 200, 50, 100]
    expect(transcriptRange(offsets, heights, 100, 200)).toEqual({ start: 1, end: 2 })
    expect(transcriptRange(offsets, heights, 301, 100)).toEqual({ start: 2, end: 4 })
    expect(transcriptRange(offsets, heights, 900, 100)).toEqual({ start: 3, end: 4 })
    expect(transcriptRange([], [], 0, 100)).toEqual({ start: 0, end: 0 })
  })

  it('mounts a bounded window and explicit active tail, discarding visited DOM', () => {
    const viewport = new ChatTranscriptViewport()
    const rows = entries(1000)
    rows[999].retained = true
    const { container } = render(<Transcript viewport={viewport} rows={rows} />)
    const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
    expect(mounted(container)).toEqual([0, 1, 2, 3, 4, 999])
    for (const index of [100, 300, 500, 700]) {
      scrollTo(scroll, index * 240)
      expect(mounted(container).length).toBeLessThanOrEqual(8)
      expect(mounted(container)).toContain(index)
      expect(mounted(container)).not.toContain(0)
      expect(mounted(container)).toContain(999)
    }
    expect(viewport.getWindow().totalHeight).toBe(240000)
  })

  it('materializes never-visited navigation targets without mounting their predecessors', () => {
    const viewport = new ChatTranscriptViewport()
    const { container } = render(<Transcript viewport={viewport} rows={entries(1000)} />)
    let target: HTMLDivElement | null = null
    act(() => {
      target = viewport.reveal(900)
    })
    expect(target).toBe(container.querySelector('[data-chat-message-id="900"]'))
    expect(mounted(container).length).toBeLessThanOrEqual(6)
    expect(mounted(container)).not.toContain(899)
    const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
    scrollTo(scroll, 900 * 240)
    expect(mounted(container)).toContain(900)
    scrollTo(scroll, 500 * 240)
    expect(mounted(container)).not.toContain(900)
  })

  it('retains focused and selected rows only while the interaction exists', () => {
    const viewport = new ChatTranscriptViewport()
    const { container } = render(
      <Transcript viewport={viewport} rows={entries(1000)} interactive />
    )
    const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
    const input = container.querySelector<HTMLInputElement>('input')!
    input.focus()
    scrollTo(scroll, 100 * 240)
    expect(mounted(container)).toContain(0)
    act(() => {
      input.blur()
      vi.runOnlyPendingTimers()
    })
    expect(mounted(container)).not.toContain(0)

    const node = container.querySelector('[data-chat-message-id="100"] span')!
    const range = document.createRange()
    range.selectNodeContents(node)
    window.getSelection()!.addRange(range)
    scrollTo(scroll, 500 * 240)
    expect(mounted(container)).toContain(100)
    act(() => {
      window.getSelection()!.removeAllRanges()
      fireEvent(document, new Event('selectionchange'))
      vi.runOnlyPendingTimers()
    })
    expect(mounted(container)).not.toContain(100)
  })

  it('keeps the same visible message and offset when older history is prepended', () => {
    const viewport = new ChatTranscriptViewport()
    const rows = entries(100, 100)
    const { container, rerender } = render(<Transcript viewport={viewport} rows={rows} />)
    const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
    scrollTo(scroll, 50 * 240 + 31)
    rerender(<Transcript viewport={viewport} rows={[...entries(20, 80), ...rows]} />)
    expect(scroll.scrollTop).toBe(70 * 240 + 31)
    expect(viewport.getVisibleTurns().has(150)).toBe(true)
    expect(mounted(container).length).toBeLessThanOrEqual(8)
  })

  it('keeps expanded disclosures mounted until they close', () => {
    const viewport = new ChatTranscriptViewport()
    const { container } = render(<Transcript viewport={viewport} rows={entries(1000)} />)
    const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
    const disclosure = container.querySelector('[data-chat-message-id="0"] span')!
    disclosure.setAttribute('aria-expanded', 'true')
    scrollTo(scroll, 500 * 240)
    expect(mounted(container)).toContain(0)
    disclosure.setAttribute('aria-expanded', 'false')
    scrollTo(scroll, 501 * 240)
    expect(mounted(container)).not.toContain(0)
  })

  it('keeps wheel movement that lands between capturing and committing a new layout', () => {
    const viewport = new ChatTranscriptViewport()
    const rows = entries(100, 100)
    const { container, rerender } = render(<Transcript viewport={viewport} rows={rows} />)
    const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
    scrollTo(scroll, 50 * 240 + 31)
    viewport.captureAnchor()
    scroll.scrollTop -= 182
    rerender(<Transcript viewport={viewport} rows={[...entries(20, 80), ...rows]} />)
    expect(scroll.scrollTop).toBe(70 * 240 + 31 - 182)
  })

  it('mounts the destination of a fast scroll before the next animation frame', () => {
    const viewport = new ChatTranscriptViewport()
    const { container } = render(<Transcript viewport={viewport} rows={entries(200)} />)
    const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
    scroll.scrollTop = 120 * 240
    fireEvent.scroll(scroll)
    expect(mounted(container)).toContain(120)
    expect(mounted(container).length).toBeLessThanOrEqual(8)
  })

  it('accounts for the older-page control disappearing above the transcript', () => {
    const viewport = new ChatTranscriptViewport()
    const rows = entries(100, 100)
    const { container, rerender } = render(
      <Transcript viewport={viewport} rows={rows} headerHeight={64} />
    )
    const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
    scrollTo(scroll, 50 * 240 + 64 + 31)
    rerender(
      <Transcript viewport={viewport} rows={[...entries(20, 80), ...rows]} headerHeight={0} />
    )
    expect(scroll.scrollTop).toBe(70 * 240 + 31)
    expect(viewport.getVisibleTurns().has(150)).toBe(true)
  })

  it('compensates measured height changes above the visible anchor', () => {
    const viewport = new ChatTranscriptViewport()
    const { container } = render(<Transcript viewport={viewport} rows={entries(100)} />)
    const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
    scrollTo(scroll, 10 * 240 + 23)
    const cell = container.querySelector('[data-chat-layout-id="8"]')!
    act(() =>
      resize(
        [
          {
            target: cell,
            borderBoxSize: [{ blockSize: 480 }],
            contentRect: box(0, 480),
          } as unknown as ResizeObserverEntry,
        ],
        {} as ResizeObserver
      )
    )
    expect(scroll.scrollTop).toBe(11 * 240 + 23)
    expect(viewport.getVisibleTurns().has(10)).toBe(true)
  })
})

it('does not revisit 20,000 historical heights when the streaming tail grows', () => {
  const viewport = new ChatTranscriptViewport()
  let historicalHeightReads = 0
  const rows = entries(20000)
  for (const row of rows) {
    Object.defineProperty(row, 'estimatedHeight', {
      get: () => {
        historicalHeightReads++
        return 240
      },
    })
  }
  rows.at(-1)!.retained = true
  const { container } = render(<Transcript viewport={viewport} rows={rows} />)
  const cell = container.querySelector('[data-chat-layout-id="19999"]')!
  const previous = viewport.getWindow()
  historicalHeightReads = 0
  for (let update = 1; update <= 20; update++) {
    act(() =>
      resize(
        [
          {
            target: cell,
            borderBoxSize: [{ blockSize: 240 + update }],
            contentRect: box(0, 240 + update),
          } as unknown as ResizeObserverEntry,
        ],
        {} as ResizeObserver
      )
    )
  }
  expect(historicalHeightReads).toBe(0)
  expect(previous.totalHeight).toBe(20000 * 240)
  expect(previous.cells.find((cell) => cell.entry.id === 19999)?.height).toBe(240)
  expect(viewport.getWindow().totalHeight).toBe(20000 * 240 + 20)
  expect(viewport.getWindow().cells.find((cell) => cell.entry.id === 19999)?.height).toBe(260)
  expect(mounted(container).length).toBeLessThan(12)
})

it('recomputes from the earliest changed cell regardless of observer ordering', () => {
  const viewport = new ChatTranscriptViewport()
  const { container } = render(<Transcript viewport={viewport} rows={entries(100)} />)
  const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
  scrollTo(scroll, 10 * 240 + 23)
  const before = viewport.getWindow()
  act(() =>
    resize(
      [10, 8].map(
        (id) =>
          ({
            target: container.querySelector(`[data-chat-layout-id="${id}"]`)!,
            borderBoxSize: [{ blockSize: 480 }],
            contentRect: box(0, 480),
          }) as unknown as ResizeObserverEntry
      ),
      {} as ResizeObserver
    )
  )
  expect(scroll.scrollTop).toBe(11 * 240 + 23)
  expect(viewport.getVisibleTurns().has(10)).toBe(true)
  expect(viewport.getWindow().totalHeight).toBe(102 * 240)
  expect(before.cells.find((cell) => cell.entry.id === 10)?.height).toBe(240)
})

it('invalidates all measured geometry after a width change', () => {
  const viewport = new ChatTranscriptViewport()
  const rows = entries(100)
  rows.at(-1)!.retained = true
  const { container } = render(<Transcript viewport={viewport} rows={rows} />)
  const scroll = container.querySelector<HTMLElement>('[data-scroll]')!
  const tail = container.querySelector('[data-chat-layout-id="99"]')!
  act(() =>
    resize(
      [
        {
          target: tail,
          borderBoxSize: [{ blockSize: 480 }],
          contentRect: box(0, 480),
        } as unknown as ResizeObserverEntry,
      ],
      {} as ResizeObserver
    )
  )
  expect(viewport.getWindow().totalHeight).toBe(101 * 240)
  Object.defineProperty(scroll, 'clientWidth', { value: 400, configurable: true })
  act(() => resize([{ target: scroll } as ResizeObserverEntry], {} as ResizeObserver))
  expect(viewport.getWindow().totalHeight).toBe(100 * 240)
  expect(viewport.getWindow().cells.find((cell) => cell.entry.id === 99)?.height).toBe(240)
})
