import { act, renderHook } from '@testing-library/react'
import type { RefObject } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useChatScroll } from '../useChatScroll'

const assignRef = <T,>(ref: RefObject<T | null>, value: T) => {
  ;(ref as { current: T | null }).current = value
}

const setupTranscript = () => {
  let resizeCallback: ResizeObserverCallback | undefined
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: ResizeObserverCallback) {
        resizeCallback = callback
      }
      observe = vi.fn()
      disconnect = vi.fn()
    }
  )
  const container = document.createElement('div')
  const viewportContent = document.createElement('div')
  const content = document.createElement('div')
  const tailSpacer = document.createElement('div')
  const activeMessage = document.createElement('div')
  let naturalHeight = 1800
  let scrollTop = 300
  const rect = (top: number, height: number) => ({ top, height, bottom: top + height }) as DOMRect
  Object.defineProperties(container, {
    clientHeight: { value: 600 },
    scrollHeight: {
      get: () =>
        Math.max(
          naturalHeight + Number.parseFloat(tailSpacer.style.height || '0'),
          Number.parseFloat(viewportContent.style.minHeight || '0')
        ),
    },
    scrollTop: {
      // Model Chromium's native clamp as the scroll range shrinks.
      get: () => {
        scrollTop = Math.min(scrollTop, container.scrollHeight - 600)
        return scrollTop
      },
      set: (value: number) => {
        scrollTop = Math.max(0, Math.min(value, container.scrollHeight - 600))
      },
    },
  })
  container.scrollTo = vi.fn((options: ScrollToOptions) => {
    container.scrollTop = options.top ?? container.scrollTop
  })
  vi.spyOn(container, 'getBoundingClientRect').mockImplementation(() => rect(0, 600))
  vi.spyOn(activeMessage, 'getBoundingClientRect').mockImplementation(() =>
    rect(348 - container.scrollTop, 40)
  )
  vi.spyOn(viewportContent, 'getBoundingClientRect').mockImplementation(() =>
    rect(-container.scrollTop, container.scrollHeight)
  )
  vi.spyOn(content, 'getBoundingClientRect').mockImplementation(() =>
    rect(-container.scrollTop, naturalHeight)
  )

  const { result, rerender, unmount } = renderHook(
    ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: false }),
    {
      initialProps: { chatHistory: [] as { id: number; role: string; streamComplete?: boolean }[] },
    }
  )
  assignRef(result.current.scrollContainerRef, container)
  assignRef(result.current.activeMessageRef, activeMessage)
  assignRef(result.current.tailSpacerRef, tailSpacer)
  result.current.scrollViewportContentRef(viewportContent)
  result.current.scrollContentRef(content)
  rerender({ chatHistory: [{ id: 1, role: 'user' }] })
  const resize = (height: number) => {
    naturalHeight = height
    resizeCallback?.([{ contentRect: { height } } as ResizeObserverEntry], {} as ResizeObserver)
  }
  const scroll = (top: number) => {
    result.current.handleUserScrollIntent({ type: 'wheel', deltaY: top - container.scrollTop })
    container.scrollTop = top
    result.current.handleScroll()
  }
  return { result, container, viewportContent, tailSpacer, resize, scroll, unmount }
}

describe('chat layout settlement', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('releases the collapsed Working height while the final answer keeps revealing', () => {
    const { result, container, viewportContent, tailSpacer, resize, unmount } = setupTranscript()
    act(() => {
      result.current.beginLayoutChange({ source: 'working', action: 'auto-collapse' })
      resize(1000)
      result.current.finishLayoutChange()
    })
    expect(viewportContent.style.minHeight).toBe('900px')
    expect(container.scrollHeight).toBe(1000)

    // The answer reveals new lines more often than the 80 ms settling window.
    for (let frame = 1; frame <= 4; frame++) {
      act(() => {
        vi.advanceTimersByTime(32)
        resize(1000 + frame * 20)
      })
    }

    expect(viewportContent.style.minHeight).toBe('900px')
    expect(tailSpacer.style.height).toBe('0px')
    expect(container.scrollHeight).toBe(1080)
    expect(container.scrollTop).toBe(300)
    unmount()
  })

  it('removes the obsolete reading-position spacer after an automatic collapse', () => {
    const { result, container, tailSpacer, resize, scroll, unmount } = setupTranscript()
    act(() => {
      scroll(1000)
      result.current.beginLayoutChange({ source: 'working', action: 'auto-collapse' })
      resize(1000)
      result.current.finishLayoutChange()
      vi.advanceTimersByTime(80)
    })

    expect(container.scrollHeight).toBe(1000)
    expect(tailSpacer.style.height).toBe('0px')
    expect(container.scrollTop).toBe(400)
    act(() => {
      scroll(350)
      resize(1100)
    })
    expect(container.scrollTop).toBe(350)
    unmount()
  })

  it('preserves the reading position when the user explicitly collapses a disclosure', () => {
    const { result, container, resize, scroll, unmount } = setupTranscript()
    act(() => {
      scroll(1000)
      result.current.beginLayoutChange({ source: 'working', action: 'collapse' })
      resize(1000)
      result.current.finishLayoutChange()
      vi.advanceTimersByTime(80)
    })

    expect(container.scrollTop).toBe(1000)
    expect(container.scrollHeight).toBe(1600)
    act(() => resize(1010))
    expect(container.scrollTop).toBe(1000)
    act(() => scroll(750))
    expect(container.scrollHeight).toBe(1350)
    expect(container.scrollTop).toBe(750)
    unmount()
  })

  it('settles after both nested panels finish even when their animations end far apart', () => {
    const { result, container, resize, scroll, unmount } = setupTranscript()
    act(() => {
      scroll(1000)
      result.current.beginLayoutChange({
        source: 'working',
        action: 'auto-collapse',
        targetId: 'outer',
      })
      result.current.beginLayoutChange({
        source: 'tool-row',
        action: 'auto-collapse',
        targetId: 'inner',
      })
      resize(1000)
      result.current.finishLayoutChange('inner')
      vi.advanceTimersByTime(180)
    })
    expect(container.scrollTop).toBe(1000)
    act(() => {
      result.current.finishLayoutChange('outer')
      vi.advanceTimersByTime(80)
    })
    expect(container.scrollTop).toBe(400)
    expect(container.scrollHeight).toBe(1000)
    unmount()
  })

  it.each(['auto-collapse', 'auto-expand'] as const)(
    'settles a Working collapse that overlaps a group %s',
    (action) => {
      const { result, container, resize, scroll, unmount } = setupTranscript()
      act(() => {
        scroll(1000)
        result.current.beginLayoutChange({ source: 'timeline-group', action })
        result.current.beginLayoutChange({ source: 'working', action: 'auto-collapse' })
        resize(1200)
        result.current.finishLayoutChange()
        vi.advanceTimersByTime(32)
      })
      expect(container.scrollTop).toBe(1000)

      act(() => {
        resize(1000)
        result.current.finishLayoutChange()
        vi.advanceTimersByTime(80)
      })
      expect(container.scrollHeight).toBe(1000)
      expect(container.scrollTop).toBe(400)
      unmount()
    }
  )
})
