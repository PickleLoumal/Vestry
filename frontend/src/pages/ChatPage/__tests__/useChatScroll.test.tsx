import { act, renderHook } from '@testing-library/react'
import type { RefObject } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { useChatScroll } from '../useChatScroll'

const assignRef = <T,>(ref: RefObject<T | null>, value: T) => {
  ;(ref as { current: T | null }).current = value
}

const setScrollMetrics = (
  element: HTMLDivElement,
  metrics: {
    scrollHeight: number
    scrollTop: number
    clientHeight: number
  }
) => {
  Object.defineProperty(element, 'scrollHeight', {
    configurable: true,
    value: metrics.scrollHeight,
  })
  Object.defineProperty(element, 'scrollTop', {
    configurable: true,
    writable: true,
    value: metrics.scrollTop,
  })
  Object.defineProperty(element, 'clientHeight', {
    configurable: true,
    value: metrics.clientHeight,
  })
}

describe('useChatScroll', () => {
  it('smooth-scrolls to the bottom anchor on the next transcript update after a user send', () => {
    const scrollIntoView = vi.fn()
    const messagesEnd = document.createElement('div')
    ;(messagesEnd as HTMLDivElement & { scrollIntoView: typeof scrollIntoView }).scrollIntoView =
      scrollIntoView

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.messagesEndRef, messagesEnd)
    result.current.requestScrollToUserMessage()

    rerender({
      chatHistory: [{ id: 1 }],
      isProcessing: true,
    })

    expect(scrollIntoView).toHaveBeenCalledTimes(1)
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth' })

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: false,
    })

    expect(scrollIntoView).toHaveBeenCalledTimes(1)
  })

  it('instant-scrolls the container while streaming if the user is near the bottom', () => {
    const container = document.createElement('div')
    setScrollMetrics(container, {
      scrollHeight: 1200,
      scrollTop: 900,
      clientHeight: 200,
    })

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [{ id: 1 }],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    result.current.handleScroll()

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: true,
    })

    expect(container.scrollTop).toBe(1200)
  })

  it('stops auto-scrolling once the user scrolls away after the programmatic-scroll guard window', () => {
    const container = document.createElement('div')
    setScrollMetrics(container, {
      scrollHeight: 1200,
      scrollTop: 900,
      clientHeight: 200,
    })

    const nowSpy = vi
      .spyOn(Date, 'now')
      .mockReturnValueOnce(1_000)
      .mockReturnValueOnce(1_050)
      .mockReturnValueOnce(1_200)

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [{ id: 1 }],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    result.current.handleScroll()

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: true,
    })

    expect(container.scrollTop).toBe(1200)

    container.scrollTop = 0
    act(() => {
      result.current.handleScroll()
    })

    setScrollMetrics(container, {
      scrollHeight: 1400,
      scrollTop: container.scrollTop,
      clientHeight: 200,
    })

    act(() => {
      result.current.handleScroll()
    })

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }, { id: 3 }],
      isProcessing: true,
    })

    expect(container.scrollTop).toBe(0)

    nowSpy.mockRestore()
  })

  it('smooth-scrolls the transcript to the top after restoring history', () => {
    vi.useFakeTimers()

    const scrollTo = vi.fn()
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo

    const { result } = renderHook(() =>
      useChatScroll({
        chatHistory: [],
        isProcessing: false,
      })
    )

    assignRef(result.current.scrollContainerRef, container)

    act(() => {
      result.current.scrollTranscriptToTop()
      vi.advanceTimersByTime(99)
    })

    expect(scrollTo).not.toHaveBeenCalled()

    act(() => {
      vi.advanceTimersByTime(1)
    })

    expect(scrollTo).toHaveBeenCalledTimes(1)
    expect(scrollTo).toHaveBeenCalledWith({ top: 0, behavior: 'smooth' })

    vi.useRealTimers()
  })
})
