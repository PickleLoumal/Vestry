import { setAppSidebarResizing } from '@/components/layout/appSidebarResizeLifecycle'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { RefObject } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { messageLayoutSignature, useChatScroll } from '../useChatScroll'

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

const mockAnchorContentGeometry = (
  container: HTMLDivElement,
  activeMessage: HTMLDivElement,
  anchorContentTop: number,
  _ignoredLegacyScrollTop?: number
) => {
  vi.spyOn(container, 'getBoundingClientRect').mockReturnValue({
    top: 0,
    left: 0,
    bottom: 600,
    right: 100,
    width: 100,
    height: 600,
    x: 0,
    y: 0,
  } as DOMRect)
  vi.spyOn(activeMessage, 'getBoundingClientRect').mockImplementation(() => {
    const top = anchorContentTop - container.scrollTop
    return {
      top,
      left: 0,
      bottom: top + 40,
      right: 100,
      width: 100,
      height: 40,
      x: 0,
      y: top,
    } as DOMRect
  })
}

describe('useChatScroll (ChatGPT-style active turn lock)', () => {
  it('does not rescan historical timelines for each active stream update', () => {
    const readKind = vi.fn(() => 'commentary')
    const history = Array.from({ length: 100 }, (_, id) => ({
      id,
      role: 'strategist',
      streamComplete: true,
      runTimeline: Array.from({ length: 20 }, (_, item) => ({
        get kind() {
          return readKind()
        },
        itemId: `${id}-${item}`,
        text: 'Historical work',
      })),
    }))
    const { rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: false }),
      { initialProps: { chatHistory: history } }
    )
    readKind.mockClear()
    for (let index = 0; index < 10; index += 1) {
      rerender({
        chatHistory: [
          ...history,
          {
            id: 100,
            role: 'strategist',
            streamComplete: false,
            runTimeline: [{ kind: 'commentary', itemId: 'active', text: `Live ${index}` }],
          },
        ],
      })
    }
    expect(readKind.mock.calls.length).toBe(0)
  })

  it('invalidates the transcript layout signature when an in-place run item grows or completes', () => {
    const baseMessage = {
      id: 2,
      role: 'strategist',
      isLoading: true,
      runTimeline: [
        {
          kind: 'commentary',
          itemId: 'message-1',
          phase: 'commentary',
          text: 'Checking',
          completedAtMs: null,
        },
        {
          kind: 'tool',
          callId: 'call-1',
          step: {
            action: 'Calling Ledger Read',
            metadata: { display: { state: 'running' } },
          },
        },
      ],
    }
    const initial = messageLayoutSignature(baseMessage)
    const commentaryGrew = messageLayoutSignature({
      ...baseMessage,
      runTimeline: [
        { ...baseMessage.runTimeline[0], text: 'Checking the ledger' },
        baseMessage.runTimeline[1],
      ],
    })
    const toolCompleted = messageLayoutSignature({
      ...baseMessage,
      runTimeline: [
        baseMessage.runTimeline[0],
        {
          ...baseMessage.runTimeline[1],
          step: {
            action: 'Finished Ledger Read',
            metadata: {
              summary: 'Ledger loaded.',
              display: { state: 'success' },
            },
          },
        },
      ],
    })

    expect(commentaryGrew).not.toBe(initial)
    expect(toolCompleted).not.toBe(initial)
  })

  it('invalidates the layout signature when a question moves from pending to answered', () => {
    const pendingQuestion = {
      id: 2,
      role: 'strategist',
      isLoading: true,
      toolPermissions: [{ callId: 'call-question', status: 'pending' }],
      runTimeline: [
        {
          kind: 'ask_question',
          callId: 'call-question',
          permission: { callId: 'call-question', status: 'pending' },
        },
      ],
    }
    const answeredQuestion = {
      ...pendingQuestion,
      toolPermissions: [{ callId: 'call-question', status: 'allowed' }],
      runTimeline: [
        {
          kind: 'ask_question',
          callId: 'call-question',
          permission: { callId: 'call-question', status: 'allowed' },
        },
      ],
    }

    expect(messageLayoutSignature(answeredQuestion)).not.toBe(
      messageLayoutSignature(pendingQuestion)
    )
  })

  it('invalidates the layout signature when a typed answer document is committed', () => {
    const base = { id: 1, role: 'strategist', content: '', document: null, attribution: null }

    expect(
      messageLayoutSignature({
        ...base,
        document: { digest: 'document-hash' },
        attribution: { graph_hash: 'graph-hash' },
      })
    ).not.toBe(messageLayoutSignature(base))
  })

  it('pins the active user turn near the top on the next transcript update after a user send', () => {
    const scrollTo = vi.fn()
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 1600,
      scrollTop: 0,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 420, 0)

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [] as { id: number }[],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }],
      isProcessing: true,
    })

    expect(scrollTo).toHaveBeenCalledTimes(1)
    expect(scrollTo).toHaveBeenCalledWith({ top: 372, behavior: 'auto' })
    expect(tailSpacer.style.height).toBe('0px')

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: false,
    })

    expect(scrollTo).toHaveBeenLastCalledWith({ top: 372, behavior: 'auto' })
  })

  it('adds only the minimal tail spacer needed to make the active turn the max scroll point', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 600,
      scrollTop: 0,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    vi.spyOn(container, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 600,
      right: 100,
      width: 100,
      height: 600,
      x: 0,
      y: 0,
    } as DOMRect)
    vi.spyOn(activeMessage, 'getBoundingClientRect').mockImplementation(
      () =>
        ({
          top: 348 - container.scrollTop,
          left: 0,
          bottom: 348 - container.scrollTop + 40,
          right: 100,
          width: 100,
          height: 40,
          x: 0,
          y: 348 - container.scrollTop,
        }) as DOMRect
    )

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [] as { id: number }[],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }],
      isProcessing: true,
    })

    expect(scrollTo).toHaveBeenCalledWith({ top: 300, behavior: 'auto' })
    expect(tailSpacer.style.height).toBe('300px')
  })

  it('does not counter-scroll when a wheel gesture starts at the bottom', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 1300,
      scrollTop: 700,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    tailSpacer.style.height = '300px'
    mockAnchorContentGeometry(container, activeMessage, 748, 0)
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

    const { result } = renderHook(() =>
      useChatScroll({
        chatHistory: [{ id: 1 }, { id: 2 }],
        isProcessing: false,
      })
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)

    nowSpy.mockReturnValue(1_300)
    act(() => {
      result.current.handleUserScrollIntent()
      result.current.handleScroll()
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(tailSpacer.style.height).toBe('300px')

    container.scrollTop = 650
    act(() => {
      result.current.handleScroll()
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(650)

    nowSpy.mockRestore()
  })

  it('releases bottom follow on the first upward pixel inside the bottom tolerance', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        container.scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 1200,
      scrollTop: 600,
      clientHeight: 600,
    })
    const tailSpacer = document.createElement('div')
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: true }),
      {
        initialProps: {
          chatHistory: [{ id: 1, role: 'strategist', content: 'settled answer' }],
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.tailSpacerRef, tailSpacer)

    nowSpy.mockReturnValue(1_300)
    act(() => {
      result.current.handleUserScrollIntent({ type: 'wheel', deltaY: -2 })
      container.scrollTop = 595
      result.current.handleScroll()
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(595)

    setScrollMetrics(container, {
      scrollHeight: 1300,
      scrollTop: 595,
      clientHeight: 600,
    })
    rerender({
      chatHistory: [
        { id: 1, role: 'strategist', content: 'settled answer' },
        { id: 2, role: 'strategist', content: 'late transcript update' },
      ],
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(595)
    nowSpy.mockRestore()
  })

  it('does not collapse the anchored layout when the user scrolls at the pinned max-scroll position', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 600,
      scrollTop: 0,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 348, 0)
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [] as { id: number }[],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }],
      isProcessing: true,
    })
    expect(container.scrollTop).toBe(300)
    expect(tailSpacer.style.height).toBe('300px')

    // A wheel tick at the pin position used to hit the isAtBottom branch, clear
    // the spacer and collapse the anchored layout. It must now be a no-op.
    nowSpy.mockReturnValue(1_300)
    act(() => {
      result.current.handleUserScrollIntent()
      result.current.handleScroll()
    })

    expect(scrollTo).toHaveBeenCalledTimes(1)
    expect(container.scrollTop).toBe(300)
    expect(tailSpacer.style.height).toBe('300px')

    nowSpy.mockRestore()
  })

  it('releases an active-turn pin on a small upward wheel from its synthetic bottom', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        container.scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 900,
      scrollTop: 300,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    tailSpacer.style.height = '300px'
    mockAnchorContentGeometry(container, activeMessage, 348)
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: true }),
      {
        initialProps: {
          chatHistory: [{ id: 1, role: 'user' }],
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    nowSpy.mockReturnValue(1_300)
    act(() => {
      result.current.handleUserScrollIntent({ type: 'wheel', deltaY: -2 })
      container.scrollTop = 295
      result.current.handleScroll()
    })

    setScrollMetrics(container, {
      scrollHeight: 1000,
      scrollTop: 295,
      clientHeight: 600,
    })
    rerender({
      chatHistory: [
        { id: 1, role: 'user' },
        { id: 2, role: 'strategist', content: 'stream growth after user moved upward' },
      ],
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(295)
    nowSpy.mockRestore()
  })

  it('gives scrollbar dragging ownership before its first movement inside the pin tolerance', () => {
    let resizeCallback: ResizeObserverCallback | null = null
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: ResizeObserverCallback) {
          resizeCallback = callback
        }
        observe = vi.fn()
        disconnect = vi.fn()
        unobserve = vi.fn()
      }
    )

    const container = document.createElement('div')
    const activeMessage = document.createElement('div')
    const viewportContent = document.createElement('div')
    const observedContent = document.createElement('div')
    const tailSpacer = document.createElement('div')
    let naturalContentHeight = 600
    let scrollTop = 0
    Object.defineProperty(container, 'clientHeight', { configurable: true, value: 600 })
    Object.defineProperty(container, 'scrollTop', {
      configurable: true,
      get: () => scrollTop,
      set: (value: number) => {
        scrollTop = value
      },
    })
    Object.defineProperty(container, 'scrollHeight', {
      configurable: true,
      get: () =>
        Math.max(
          naturalContentHeight + Number.parseFloat(tailSpacer.style.height || '0'),
          Number.parseFloat(viewportContent.style.minHeight || '0')
        ),
    })
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') scrollTop = options.top
    })
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    mockAnchorContentGeometry(container, activeMessage, 348)
    vi.spyOn(observedContent, 'getBoundingClientRect').mockImplementation(
      () => ({ height: naturalContentHeight }) as DOMRect
    )

    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: true }),
      { initialProps: { chatHistory: [] as { id: number; role: string }[] } }
    )
    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.scrollViewportContentRef(viewportContent)
    result.current.scrollContentRef(observedContent)
    result.current.requestScrollToActiveMessage()
    rerender({ chatHistory: [{ id: 1, role: 'user' }] })
    expect(container.scrollTop).toBe(300)
    scrollTo.mockClear()

    act(() => {
      result.current.handleUserScrollIntent({ type: 'pointerdown' })
      scrollTop = 295
      result.current.handleScroll()
    })

    naturalContentHeight = 650
    act(() => {
      resizeCallback?.(
        [{ contentRect: { height: 650 } } as ResizeObserverEntry],
        {} as ResizeObserver
      )
    })

    expect(container.scrollTop).toBe(295)
    expect(scrollTo).not.toHaveBeenCalled()

    act(() => {
      scrollTop = 250
      result.current.handleScroll()
      scrollTop = 300
      result.current.handleScroll()
    })
    expect(activeMessage.getBoundingClientRect().top).toBe(48)
    expect(scrollTo).not.toHaveBeenCalled()

    vi.unstubAllGlobals()
  })

  it('does not reacquire scrollbar ownership after the turn has settled', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') container.scrollTop = options.top
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, { scrollHeight: 900, scrollTop: 300, clientHeight: 600 })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    tailSpacer.style.height = '300px'
    mockAnchorContentGeometry(container, activeMessage, 348)

    const settledHistory = [
      { id: 1, role: 'user', content: 'Question' },
      {
        id: 2,
        role: 'strategist',
        content: 'Settled answer',
        isLoading: false,
        streamComplete: true,
      },
    ]
    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: false }),
      { initialProps: { chatHistory: settledHistory } }
    )
    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()
    rerender({ chatHistory: settledHistory.map((message) => ({ ...message })) })
    scrollTo.mockClear()

    act(() => {
      result.current.handleUserScrollIntent({ type: 'pointerdown' })
      container.scrollTop = 295
      result.current.handleScroll()
    })
    rerender({
      chatHistory: [settledHistory[0], { ...settledHistory[1], content: 'Settled answer.' }],
    })

    expect(container.scrollTop).toBe(295)
    expect(scrollTo).not.toHaveBeenCalled()

    act(() => {
      container.scrollTop = 300
      result.current.handleScroll()
    })
    expect(activeMessage.getBoundingClientRect().top).toBe(48)
  })

  it('keeps the anchor spacer in sync while paused so content growth shrinks it without scrolling', () => {
    let resizeCallback: ResizeObserverCallback | null = null
    const observe = vi.fn()
    const disconnect = vi.fn()
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: ResizeObserverCallback) {
          resizeCallback = callback
        }
        observe = observe
        disconnect = disconnect
        unobserve = vi.fn()
      }
    )

    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 600,
      scrollTop: 0,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 348, 0)
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [] as { id: number }[],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)

    const content = document.createElement('div')
    vi.spyOn(content, 'getBoundingClientRect').mockReturnValue({ height: 600 } as DOMRect)
    act(() => {
      result.current.scrollContentRef(content)
    })

    result.current.requestScrollToActiveMessage()
    rerender({
      chatHistory: [{ id: 1 }],
      isProcessing: true,
    })
    expect(container.scrollTop).toBe(300)
    expect(tailSpacer.style.height).toBe('300px')

    // User scrolls up well past the pin tolerance -> paused. (scrollHeight now
    // reflects the 300px spacer that the pin applied: 600 base + 300 spacer.)
    setScrollMetrics(container, {
      scrollHeight: 900,
      scrollTop: 100,
      clientHeight: 600,
    })
    nowSpy.mockReturnValue(1_300)
    act(() => {
      result.current.handleUserScrollIntent()
      result.current.handleScroll()
    })

    expect(observe).toHaveBeenCalledWith(content, { box: 'border-box' })

    // The observed border box grows by 200px while the content box is unchanged.
    // This is the same geometry change as the transcript's composer padding.
    // scrollHeight 1100 = 800px border box + the 300px spacer still applied.
    setScrollMetrics(container, {
      scrollHeight: 1100,
      scrollTop: 100,
      clientHeight: 600,
    })
    act(() => {
      setAppSidebarResizing(true)
      resizeCallback?.(
        [
          {
            contentRect: { height: 600 },
            borderBoxSize: [{ blockSize: 800 }],
          } as unknown as ResizeObserverEntry,
        ],
        {} as ResizeObserver
      )
    })

    // Shell resizing defers Lenis/anchor geometry instead of doing it on every
    // width frame.
    expect(tailSpacer.style.height).toBe('300px')

    act(() => {
      setAppSidebarResizing(false)
    })

    // Spacer shrinks so the anchor position stays the exact max scroll bound,
    // and the paused viewport is left untouched.
    expect(tailSpacer.style.height).toBe('100px')
    expect(container.scrollTop).toBe(100)
    expect(scrollTo).toHaveBeenCalledTimes(1)

    nowSpy.mockRestore()
    vi.unstubAllGlobals()
  })

  it('retries the active-turn scroll when the anchor ref attaches on the next frame', () => {
    const scrollTo = vi.fn()
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 1600,
      scrollTop: 0,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 300, 0)

    const rafCallbacks: FrameRequestCallback[] = []
    const rafSpy = vi
      .spyOn(window, 'requestAnimationFrame')
      .mockImplementation((callback: FrameRequestCallback) => {
        rafCallbacks.push(callback)
        return rafCallbacks.length
      })
    const cancelSpy = vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {})

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [] as { id: number }[],
          isProcessing: false,
        },
      }
    )

    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }],
      isProcessing: true,
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(rafCallbacks.length).toBeGreaterThan(0)

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    act(() => {
      const callback = rafCallbacks.shift()
      callback?.(16)
    })

    expect(scrollTo).toHaveBeenCalledTimes(1)
    expect(scrollTo).toHaveBeenCalledWith({ top: 252, behavior: 'auto' })

    rafSpy.mockRestore()
    cancelSpy.mockRestore()
  })

  it('keeps the active user turn locked while streaming', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 1200,
      scrollTop: 900,
      clientHeight: 200,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 400, 900)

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
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: true,
    })

    expect(scrollTo).toHaveBeenCalledWith({ top: 352, behavior: 'auto' })
    expect(container.scrollTop).toBe(352)
  })

  it('keeps the active-turn scroll range stable across transient runtime height shrink', () => {
    let resizeCallback: ResizeObserverCallback | null = null
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: ResizeObserverCallback) {
          resizeCallback = callback
        }
        observe = vi.fn()
        disconnect = vi.fn()
        unobserve = vi.fn()
      }
    )

    const container = document.createElement('div')
    const activeMessage = document.createElement('div')
    const viewportContent = document.createElement('div')
    const observedContent = document.createElement('div')
    const tailSpacer = document.createElement('div')
    let naturalContentHeight = 600
    let scrollTop = 0

    Object.defineProperty(container, 'clientHeight', { configurable: true, value: 600 })
    Object.defineProperty(container, 'scrollTop', {
      configurable: true,
      get: () => scrollTop,
      set: (value: number) => {
        scrollTop = value
      },
    })
    Object.defineProperty(container, 'scrollHeight', {
      configurable: true,
      get: () => {
        const tailHeight = Number.parseFloat(tailSpacer.style.height || '0')
        const viewportFloor = Number.parseFloat(viewportContent.style.minHeight || '0')
        return Math.max(naturalContentHeight + tailHeight, viewportFloor)
      },
    })
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') scrollTop = options.top
    })
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    mockAnchorContentGeometry(container, activeMessage, 348)
    vi.spyOn(observedContent, 'getBoundingClientRect').mockImplementation(
      () => ({ height: naturalContentHeight }) as DOMRect
    )

    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: true }),
      { initialProps: { chatHistory: [] as { id: number; role: string; content?: string }[] } }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.scrollViewportContentRef(viewportContent)
    result.current.scrollContentRef(observedContent)
    result.current.requestScrollToActiveMessage()
    rerender({ chatHistory: [{ id: 1, role: 'user' }] })

    expect(container.scrollTop).toBe(300)
    expect(activeMessage.getBoundingClientRect().top).toBe(48)

    naturalContentHeight = 780
    act(() => {
      resizeCallback?.(
        [{ contentRect: { height: 780 } } as ResizeObserverEntry],
        {} as ResizeObserver
      )
    })
    expect(container.scrollTop).toBe(300)
    scrollTo.mockClear()

    // Runtime topology can briefly replace a tall live row with a shorter grouped
    // row before the next ResizeObserver delivery. The scroll range itself must
    // not collapse in that browser-layout frame and then be repaired afterwards.
    naturalContentHeight = 650
    scrollTop = Math.min(scrollTop, container.scrollHeight - container.clientHeight)

    expect(container.scrollTop).toBe(300)
    expect(activeMessage.getBoundingClientRect().top).toBe(48)

    act(() => {
      resizeCallback?.(
        [{ contentRect: { height: 650 } } as ResizeObserverEntry],
        {} as ResizeObserver
      )
    })
    expect(container.scrollTop).toBe(300)
    expect(activeMessage.getBoundingClientRect().top).toBe(48)
    expect(scrollTo).not.toHaveBeenCalled()

    vi.unstubAllGlobals()
  })

  it('releases the active turn lock when the user scrolls away during streaming', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 1200,
      scrollTop: 900,
      clientHeight: 200,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 400, 900)
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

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
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: true,
    })
    expect(container.scrollTop).toBe(352)

    nowSpy.mockReturnValue(1_200)
    act(() => {
      result.current.handleUserScrollIntent()
    })
    container.scrollTop = 120
    act(() => {
      result.current.handleScroll()
    })

    setScrollMetrics(container, {
      scrollHeight: 1300,
      scrollTop: container.scrollTop,
      clientHeight: 200,
    })

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }, { id: 3 }],
      isProcessing: true,
    })

    expect(scrollTo).toHaveBeenCalledTimes(1)
    expect(container.scrollTop).toBe(120)
    expect(tailSpacer.style.height).toBe('0px')

    nowSpy.mockRestore()
  })

  it('resumes bottom follow instead of active-turn pinning when the anchor is above the viewport', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 1200,
      scrollTop: 900,
      clientHeight: 200,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    vi.spyOn(container, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 200,
      right: 100,
      width: 100,
      height: 200,
      x: 0,
      y: 0,
    } as DOMRect)
    vi.spyOn(activeMessage, 'getBoundingClientRect').mockImplementation(
      () =>
        ({
          top: 400 - container.scrollTop,
          left: 0,
          bottom: 400 - container.scrollTop + 40,
          right: 100,
          width: 100,
          height: 40,
          x: 0,
          y: 400 - container.scrollTop,
        }) as DOMRect
    )
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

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
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: true,
    })
    expect(container.scrollTop).toBe(352)

    nowSpy.mockReturnValue(1_200)
    act(() => {
      result.current.handleUserScrollIntent()
    })
    container.scrollTop = 120
    act(() => {
      result.current.handleScroll()
    })

    setScrollMetrics(container, {
      scrollHeight: 1300,
      scrollTop: 1100,
      clientHeight: 200,
    })
    nowSpy.mockReturnValue(1_500)
    act(() => {
      result.current.handleUserScrollIntent()
      result.current.handleScroll()
    })

    expect(scrollTo).toHaveBeenLastCalledWith({ top: 1100, behavior: 'auto' })
    expect(container.scrollTop).toBe(1100)

    setScrollMetrics(container, {
      scrollHeight: 1300,
      scrollTop: container.scrollTop,
      clientHeight: 200,
    })
    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }, { id: 3 }],
      isProcessing: true,
    })

    expect(scrollTo).toHaveBeenLastCalledWith({ top: 1100, behavior: 'auto' })

    nowSpy.mockRestore()
  })

  it('hands control to the user on any real scroll movement during active-turn follow', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 12661,
      scrollTop: 11455.5,
      clientHeight: 1177,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 11503.5, 0)
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [{ id: 1 }, { id: 2 }],
          isProcessing: true,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()
    scrollTo.mockClear()

    nowSpy.mockReturnValue(1_200)
    act(() => {
      result.current.handleUserScrollIntent()
      container.scrollTop = 11420
      result.current.handleScroll()
    })

    // Explicit user movement owns the viewport, even when it remains within the
    // old 48px "still pinned" tolerance.
    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(11420)

    setScrollMetrics(container, {
      scrollHeight: 12720,
      scrollTop: container.scrollTop,
      clientHeight: 1177,
    })
    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }, { id: 3 }],
      isProcessing: true,
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(11420)

    nowSpy.mockRestore()
  })

  it('preserves the viewport across an interactive layout change and stays paused afterward', async () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 900,
      scrollTop: 300,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    const viewportContent = document.createElement('div')
    vi.spyOn(viewportContent, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 900,
      right: 100,
      width: 100,
      height: 900,
      x: 0,
      y: 0,
    } as DOMRect)
    tailSpacer.style.height = '300px'
    mockAnchorContentGeometry(container, activeMessage, 348)

    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: true }),
      {
        initialProps: {
          chatHistory: [{ id: 1, role: 'user' }],
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.scrollViewportContentRef(viewportContent)

    act(() => {
      result.current.beginLayoutChange()
    })

    // The scroll range is frozen before the disclosure starts shrinking. This
    // prevents Chromium from clamping scrollTop during the animation and then
    // visibly snapping back in the completion callback.
    expect(viewportContent.style.minHeight).toBe('900px')

    // Collapsing content can clamp the native scroll position before React's
    // layout effects run. The scroll owner must restore both geometry and view.
    setScrollMetrics(container, {
      scrollHeight: 700,
      scrollTop: 100,
      clientHeight: 600,
    })
    Object.defineProperty(container, 'scrollHeight', {
      configurable: true,
      get: () =>
        Math.max(
          400 + Number.parseFloat(tailSpacer.style.height || '0'),
          Number.parseFloat(viewportContent.style.minHeight || '0')
        ),
    })
    act(() => {
      result.current.finishLayoutChange()
    })

    await waitFor(() => expect(tailSpacer.style.height).toBe('0px'))
    expect(viewportContent.style.minHeight).toBe('900px')
    expect(container.scrollTop).toBe(300)

    scrollTo.mockClear()
    setScrollMetrics(container, {
      scrollHeight: 760,
      scrollTop: container.scrollTop,
      clientHeight: 600,
    })
    Object.defineProperty(container, 'scrollHeight', {
      configurable: true,
      get: () => Math.max(760, Number.parseFloat(viewportContent.style.minHeight || '0')),
    })
    rerender({
      chatHistory: [
        { id: 1, role: 'user' },
        { id: 2, role: 'strategist', content: 'increment' },
      ],
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(300)
  })

  it('anchors an older turn disclosure to its own trigger instead of the latest turn', async () => {
    let transcriptHeight = 1600
    let latestTurnContentTop = 1300
    const oldTurnTriggerContentTop = 1000
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        container.scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    Object.defineProperties(container, {
      scrollHeight: {
        configurable: true,
        get: () => transcriptHeight + Number.parseFloat(tailSpacer.style.height || '0'),
      },
      scrollTop: {
        configurable: true,
        writable: true,
        value: 900,
      },
      clientHeight: {
        configurable: true,
        value: 600,
      },
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    const viewportContent = document.createElement('div')
    const oldTurnTrigger = document.createElement('button')
    oldTurnTrigger.setAttribute('aria-controls', 'old-turn-working-panel steering-work-panel')
    container.append(oldTurnTrigger)
    document.body.append(container)

    vi.spyOn(container, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 600,
      right: 100,
      width: 100,
      height: 600,
      x: 0,
      y: 0,
    } as DOMRect)
    vi.spyOn(activeMessage, 'getBoundingClientRect').mockImplementation(() => {
      const top = latestTurnContentTop - container.scrollTop
      return {
        top,
        left: 0,
        bottom: top + 40,
        right: 100,
        width: 100,
        height: 40,
        x: 0,
        y: top,
      } as DOMRect
    })
    vi.spyOn(oldTurnTrigger, 'getBoundingClientRect').mockImplementation(() => {
      const top = oldTurnTriggerContentTop - container.scrollTop
      return {
        top,
        left: 0,
        bottom: top + 32,
        right: 100,
        width: 100,
        height: 32,
        x: 0,
        y: top,
      } as DOMRect
    })
    vi.spyOn(viewportContent, 'getBoundingClientRect').mockImplementation(
      () =>
        ({
          top: 0,
          left: 0,
          bottom: transcriptHeight,
          right: 100,
          width: 100,
          height: transcriptHeight,
          x: 0,
          y: 0,
        }) as DOMRect
    )
    tailSpacer.style.height = '300px'

    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: true }),
      {
        initialProps: {
          chatHistory: [{ id: 1, role: 'user' }],
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.scrollViewportContentRef(viewportContent)

    act(() => {
      result.current.beginLayoutChange({
        source: 'working',
        action: 'expand',
        targetId: 'old-turn-working-panel',
      })
      transcriptHeight += 200
      latestTurnContentTop += 200
      result.current.finishLayoutChange()
    })

    // Keep the latest bubble reachable while the older disclosure stays at its clicked position.
    await waitFor(() => expect(viewportContent.style.minHeight).toBe('2052px'))
    expect(oldTurnTrigger.getBoundingClientRect().top).toBe(100)
    expect(container.scrollTop).toBe(900)

    scrollTo.mockClear()
    rerender({
      chatHistory: [
        { id: 1, role: 'user' },
        { id: 2, role: 'strategist', content: 'stream update after older turn expanded' },
      ],
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(900)
    container.remove()
  })

  it('settles overlapping layout changes through one self-healing release window', async () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 900,
      scrollTop: 300,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    const viewportContent = document.createElement('div')
    vi.spyOn(viewportContent, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 900,
      right: 100,
      width: 100,
      height: 900,
      x: 0,
      y: 0,
    } as DOMRect)
    tailSpacer.style.height = '300px'
    mockAnchorContentGeometry(container, activeMessage, 348)

    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: true }),
      {
        initialProps: {
          chatHistory: [{ id: 1, role: 'user' }],
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.scrollViewportContentRef(viewportContent)

    act(() => {
      result.current.requestScrollToActiveMessage()
      result.current.beginLayoutChange()
      result.current.beginLayoutChange()
    })

    expect(viewportContent.style.minHeight).toBe('900px')

    act(() => {
      result.current.finishLayoutChange()
    })

    expect(viewportContent.style.minHeight).toBe('900px')
    expect(tailSpacer.style.height).toBe('300px')

    await waitFor(() => expect(tailSpacer.style.height).toBe('0px'))
    expect(viewportContent.style.minHeight).toBe('900px')

    scrollTo.mockClear()
    setScrollMetrics(container, {
      scrollHeight: 950,
      scrollTop: container.scrollTop,
      clientHeight: 600,
    })
    rerender({
      chatHistory: [
        { id: 1, role: 'user' },
        { id: 2, role: 'strategist', content: 'stream update after parallel tools' },
      ],
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(300)
  })

  it('lets a downward wheel take ownership during a disclosure animation', async () => {
    const container = document.createElement('div')
    setScrollMetrics(container, {
      scrollHeight: 1200,
      scrollTop: 300,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    const viewportContent = document.createElement('div')
    vi.spyOn(viewportContent, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 1200,
      right: 100,
      width: 100,
      height: 1200,
      x: 0,
      y: 0,
    } as DOMRect)
    tailSpacer.style.height = '300px'
    mockAnchorContentGeometry(container, activeMessage, 348)

    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: true }),
      {
        initialProps: {
          chatHistory: [{ id: 1, role: 'user' }],
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.scrollViewportContentRef(viewportContent)

    act(() => {
      result.current.requestScrollToActiveMessage()
      result.current.beginLayoutChange()
      result.current.handleUserScrollIntent({ type: 'wheel', deltaY: 120 })
      container.scrollTop = 400
      result.current.handleScroll()
    })

    rerender({
      chatHistory: [
        { id: 1, role: 'user' },
        { id: 2, role: 'strategist', content: 'stream update' },
      ],
    })

    expect(container.scrollTop).toBe(400)
    expect(tailSpacer.style.height).toBe('300px')

    act(() => {
      result.current.finishLayoutChange()
    })

    await waitFor(() => expect(tailSpacer.style.height).toBe('0px'))
    expect(viewportContent.style.minHeight).toBe('900px')
    expect(container.scrollTop).toBe(400)
  })

  it('does not turn an active-turn anchor into bottom follow at the synthetic max during disclosure', async () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 900,
      scrollTop: 300,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    const viewportContent = document.createElement('div')
    vi.spyOn(viewportContent, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 900,
      right: 100,
      width: 100,
      height: 900,
      x: 0,
      y: 0,
    } as DOMRect)
    tailSpacer.style.height = '300px'
    mockAnchorContentGeometry(container, activeMessage, 348)

    const { result, rerender } = renderHook(
      ({ chatHistory }) => useChatScroll({ chatHistory, isProcessing: true }),
      {
        initialProps: {
          chatHistory: [{ id: 1, role: 'user' }],
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.scrollViewportContentRef(viewportContent)

    act(() => {
      result.current.requestScrollToActiveMessage()
      result.current.beginLayoutChange()
      result.current.handleUserScrollIntent({ type: 'wheel', deltaY: 120 })
      setScrollMetrics(container, {
        scrollHeight: 1000,
        scrollTop: 400,
        clientHeight: 600,
      })
      result.current.handleScroll()
    })

    expect(tailSpacer.style.height).toBe('300px')
    scrollTo.mockClear()

    act(() => {
      result.current.finishLayoutChange()
    })
    await waitFor(() => expect(tailSpacer.style.height).toBe('0px'))
    expect(viewportContent.style.minHeight).toBe('900px')

    act(() => {
      result.current.handleUserScrollIntent({ type: 'wheel', deltaY: -120 })
      container.scrollTop = 300
      result.current.handleScroll()
    })
    expect(activeMessage.getBoundingClientRect().top).toBe(48)

    setScrollMetrics(container, {
      scrollHeight: 1100,
      scrollTop: container.scrollTop,
      clientHeight: 600,
    })
    rerender({
      chatHistory: [
        { id: 1, role: 'user' },
        { id: 2, role: 'strategist', content: 'stream update' },
      ],
    })

    expect(scrollTo).not.toHaveBeenCalled()
    expect(container.scrollTop).toBe(300)
  })

  it('keeps auto-follow enabled when layout shifts clamp scroll without user intent', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 5484,
      scrollTop: 4280,
      clientHeight: 1224,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    vi.spyOn(container, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 1224,
      right: 100,
      width: 100,
      height: 1224,
      x: 0,
      y: 0,
    } as DOMRect)
    vi.spyOn(activeMessage, 'getBoundingClientRect').mockImplementation(
      () =>
        ({
          top: 4328 - container.scrollTop,
          left: 0,
          bottom: 4328 - container.scrollTop + 40,
          right: 100,
          width: 100,
          height: 40,
          x: 0,
          y: 4328 - container.scrollTop,
        }) as DOMRect
    )
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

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
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: true,
    })
    expect(container.scrollTop).toBe(4280)

    nowSpy.mockReturnValue(1_300)
    setScrollMetrics(container, {
      scrollHeight: 4695,
      scrollTop: 3471,
      clientHeight: 1224,
    })
    act(() => {
      result.current.handleScroll()
    })

    setScrollMetrics(container, {
      scrollHeight: 5484,
      scrollTop: container.scrollTop,
      clientHeight: 1224,
    })
    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }, { id: 3 }],
      isProcessing: true,
    })

    expect(scrollTo).toHaveBeenLastCalledWith({ top: 4280, behavior: 'auto' })
    expect(container.scrollTop).toBe(4280)

    nowSpy.mockRestore()
  })

  it('keeps active-turn follow when a resumed scroll is clamped to the synthetic bottom', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 7193,
      scrollTop: 5968,
      clientHeight: 1224,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    vi.spyOn(container, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 1224,
      right: 100,
      width: 100,
      height: 1224,
      x: 0,
      y: 0,
    } as DOMRect)
    vi.spyOn(activeMessage, 'getBoundingClientRect').mockImplementation(
      () =>
        ({
          top: 6016 - container.scrollTop,
          left: 0,
          bottom: 6016 - container.scrollTop + 40,
          right: 100,
          width: 100,
          height: 40,
          x: 0,
          y: 6016 - container.scrollTop,
        }) as DOMRect
    )
    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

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
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: true,
    })
    expect(container.scrollTop).toBe(5968)

    nowSpy.mockReturnValue(1_300)
    act(() => {
      result.current.handleUserScrollIntent()
    })
    setScrollMetrics(container, {
      scrollHeight: 6550,
      scrollTop: 5326,
      clientHeight: 1224,
    })
    act(() => {
      result.current.handleScroll()
    })

    setScrollMetrics(container, {
      scrollHeight: 7193,
      scrollTop: container.scrollTop,
      clientHeight: 1224,
    })
    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }, { id: 3 }],
      isProcessing: true,
    })

    expect(scrollTo).toHaveBeenLastCalledWith({ top: 5968, behavior: 'auto' })
    expect(container.scrollTop).toBe(5968)

    nowSpy.mockRestore()
  })

  it('realigns the active user turn after streaming completion updates the transcript', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 600,
      scrollTop: 0,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    let anchorContentTop = 348
    vi.spyOn(container, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      left: 0,
      bottom: 600,
      right: 100,
      width: 100,
      height: 600,
      x: 0,
      y: 0,
    } as DOMRect)
    vi.spyOn(activeMessage, 'getBoundingClientRect').mockImplementation(
      () =>
        ({
          top: anchorContentTop - container.scrollTop,
          left: 0,
          bottom: anchorContentTop - container.scrollTop + 40,
          right: 100,
          width: 100,
          height: 40,
          x: 0,
          y: anchorContentTop - container.scrollTop,
        }) as DOMRect
    )
    const rafCallbacks: FrameRequestCallback[] = []
    const rafSpy = vi
      .spyOn(window, 'requestAnimationFrame')
      .mockImplementation((callback: FrameRequestCallback) => {
        rafCallbacks.push(callback)
        return rafCallbacks.length
      })
    const cancelSpy = vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {})

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [] as { id: number }[],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }],
      isProcessing: true,
    })
    expect(container.scrollTop).toBe(300)

    anchorContentTop = 328
    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: false,
    })

    expect(scrollTo).toHaveBeenLastCalledWith({ top: 280, behavior: 'auto' })
    expect(container.scrollTop).toBe(280)

    rafSpy.mockRestore()
    cancelSpy.mockRestore()
  })

  it('continues auto-following the active user turn after streaming ends', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 600,
      scrollTop: 0,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 348, 0)

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [] as { id: number }[],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [{ id: 1 }],
      isProcessing: true,
    })
    expect(tailSpacer.style.height).toBe('300px')

    rerender({
      chatHistory: [{ id: 1 }, { id: 2 }],
      isProcessing: false,
    })
    expect(scrollTo).toHaveBeenLastCalledWith({ top: 300, behavior: 'auto' })

    act(() => {
      result.current.handleScroll()
    })
    expect(scrollTo).toHaveBeenLastCalledWith({ top: 300, behavior: 'auto' })
  })

  it('stops auto-following once the user scrolls away after the programmatic-scroll guard window', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 1200,
      scrollTop: 900,
      clientHeight: 200,
    })

    const nowSpy = vi.spyOn(Date, 'now').mockReturnValue(1_000)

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

    expect(container.scrollTop).toBe(1000)

    nowSpy.mockReturnValue(1_300)
    act(() => {
      result.current.handleUserScrollIntent()
    })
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

  it('restores the history bottom once and respects a subsequent wheel gesture', () => {
    vi.useFakeTimers()
    try {
      const container = document.createElement('div')
      setScrollMetrics(container, { scrollHeight: 1800, clientHeight: 600, scrollTop: 0 })
      container.scrollTo = vi.fn((options: ScrollToOptions) => {
        container.scrollTop = options.top ?? 0
      })
      const { result } = renderHook(() => useChatScroll({ chatHistory: [], isProcessing: false }))
      assignRef(result.current.scrollContainerRef, container)
      act(() => result.current.scrollTranscriptToBottom())
      expect(container.scrollTop).toBe(1200)
      act(() => {
        result.current.handleUserScrollIntent({ type: 'wheel', deltaY: -300 })
        container.scrollTop -= 300
        result.current.handleScroll()
        vi.advanceTimersByTime(200)
      })
      expect(container.scrollTop).toBe(900)
      expect(container.scrollTo).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('re-establishes the anchor bound for a restored transcript without an isProcessing edge', () => {
    const scrollTo = vi.fn()
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 600,
      scrollTop: 0,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 348, 0)

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [] as { id: number; role?: string }[],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)

    // Page refresh: the transcript hydrates with a settled turn. No send, no
    // isProcessing transition, no requestScrollToActiveMessage call.
    rerender({
      chatHistory: [
        { id: 1, role: 'user' },
        { id: 2, role: 'strategist' },
      ],
      isProcessing: false,
    })

    // The anchor bound is restored so the last turn can still be scrolled up to
    // the anchor position.
    expect(tailSpacer.style.height).toBe('300px')
  })

  it('pins a newly appended user turn without an explicit pin request', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 1600,
      scrollTop: 0,
      clientHeight: 600,
    })
    const activeMessage = document.createElement('div')
    const tailSpacer = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 420, 0)

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [] as { id: number; role?: string }[],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    assignRef(result.current.tailSpacerRef, tailSpacer)

    // A user turn appears at the tail (in flight) — the declarative anchor must
    // pin it near the top even though requestScrollToActiveMessage never ran
    // (e.g. the isProcessing edge was swallowed by a refresh-replayed run).
    rerender({
      chatHistory: [{ id: 1, role: 'user' }],
      isProcessing: true,
    })

    expect(scrollTo).toHaveBeenCalledWith({ top: 372, behavior: 'auto' })
  })

  it('does not re-pin the active turn for feedback-only message updates', () => {
    const scrollTo = vi.fn((options: ScrollToOptions) => {
      if (typeof options.top === 'number') {
        ;(container as { scrollTop: number }).scrollTop = options.top
      }
    })
    const container = document.createElement('div')
    ;(container as HTMLDivElement & { scrollTo: typeof scrollTo }).scrollTo = scrollTo
    setScrollMetrics(container, {
      scrollHeight: 8059,
      scrollTop: 6835.5,
      clientHeight: 1224,
    })
    const activeMessage = document.createElement('div')
    mockAnchorContentGeometry(container, activeMessage, 6882.375, 0)

    const { result, rerender } = renderHook(
      ({ chatHistory, isProcessing }) => useChatScroll({ chatHistory, isProcessing }),
      {
        initialProps: {
          chatHistory: [
            { id: 1, role: 'user', content: 'Question' },
            { id: 2, role: 'strategist', content: 'Answer', feedback: null },
          ],
          isProcessing: false,
        },
      }
    )

    assignRef(result.current.scrollContainerRef, container)
    assignRef(result.current.activeMessageRef, activeMessage)
    result.current.requestScrollToActiveMessage()

    rerender({
      chatHistory: [
        { id: 1, role: 'user', content: 'Question' },
        { id: 2, role: 'strategist', content: 'Answer.', feedback: null },
      ],
      isProcessing: false,
    })

    expect(scrollTo).toHaveBeenCalledTimes(1)

    rerender({
      chatHistory: [
        { id: 1, role: 'user', content: 'Question' },
        { id: 2, role: 'strategist', content: 'Answer.', feedback: 'up' },
      ],
      isProcessing: false,
    })

    expect(scrollTo).toHaveBeenCalledTimes(1)
  })
})
