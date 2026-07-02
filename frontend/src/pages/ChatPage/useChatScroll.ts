import Lenis from 'lenis'
import 'lenis/dist/lenis.css'
import {
  type RefCallback,
  type RefObject,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
} from 'react'

interface UseChatScrollOptions {
  chatHistory: readonly unknown[]
  isProcessing: boolean
}

interface UseChatScrollResult {
  activeMessageRef: RefObject<HTMLDivElement | null>
  scrollContainerRef: RefObject<HTMLDivElement | null>
  scrollContentRef: RefCallback<HTMLDivElement>
  messagesEndRef: RefObject<HTMLDivElement | null>
  tailSpacerRef: RefObject<HTMLDivElement | null>
  handleScroll: () => void
  handleUserScrollIntent: () => void
  /** ChatGPT-style: after send, pin the current user turn near the top. */
  requestScrollToActiveMessage: () => void
  scrollTranscriptToBottom: () => void
}

type FollowMode = 'bottom' | 'active-turn' | 'paused'

const ACTIVE_TURN_TOP_OFFSET_PX = 48
const PROGRAMMATIC_SCROLL_GUARD_MS = 150
const FOLLOW_RETRY_FRAMES = 8
const RESUME_SCROLL_THRESHOLD_PX = 10
const USER_SCROLL_INTENT_WINDOW_MS = 900
const ENABLE_CHAT_LENIS = import.meta.env.MODE !== 'test'

const arrayLength = (value: unknown): number => (Array.isArray(value) ? value.length : 0)

const objectKeyCount = (value: unknown): number =>
  value && typeof value === 'object' && !Array.isArray(value) ? Object.keys(value).length : 0

const stringValue = (value: unknown): string => (typeof value === 'string' ? value : '')

const maxScrollTopFor = (container: HTMLElement) =>
  Math.max(0, container.scrollHeight - container.clientHeight)

const tailSpacerHeightFor = (tailSpacer: HTMLElement | null) => {
  if (!tailSpacer) return 0
  const inlineHeight = Number.parseFloat(tailSpacer.style.height)
  if (Number.isFinite(inlineHeight)) return inlineHeight
  return tailSpacer.getBoundingClientRect().height
}

const isAtBottom = (container: HTMLElement) => {
  const maxScrollTop = maxScrollTopFor(container)
  return maxScrollTop - Math.min(container.scrollTop, maxScrollTop) <= RESUME_SCROLL_THRESHOLD_PX
}

const messageLayoutSignature = (message: unknown): string => {
  if (!message || typeof message !== 'object' || Array.isArray(message)) {
    return String(message)
  }

  const m = message as Record<string, unknown>
  return [
    m.id,
    m.role,
    m.isLoading === true ? 'loading' : 'idle',
    m.sseComplete === false ? 'streaming' : 'complete',
    stringValue(m.content),
    stringValue(m.reasoningText),
    arrayLength(m.thinkingSteps),
    arrayLength(m.parts),
    arrayLength(m.facts),
    arrayLength(m.sourceUrls),
    arrayLength(m.sources),
    arrayLength(m.references),
    arrayLength(m.verifiedClaims),
    arrayLength(m.proposalGroups),
    arrayLength(m.toolPermissions),
    objectKeyCount(m.formulas),
  ].join(':')
}

export function useChatScroll({
  chatHistory,
  isProcessing,
}: UseChatScrollOptions): UseChatScrollResult {
  void isProcessing
  const activeMessageRef = useRef<HTMLDivElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const tailSpacerRef = useRef<HTMLDivElement>(null)
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const resizeObserverRef = useRef<ResizeObserver | null>(null)
  const lenisRef = useRef<Lenis | null>(null)
  const lenisWrapperRef = useRef<HTMLDivElement | null>(null)
  const lenisContentRef = useRef<HTMLDivElement | null>(null)
  const lenisSetupRafRef = useRef<number | null>(null)
  const scrollContentElementRef = useRef<HTMLDivElement | null>(null)
  const followModeRef = useRef<FollowMode>('bottom')
  const lastProgrammaticScroll = useRef(0)
  const pendingFollowRaf = useRef<number | null>(null)
  const lastUserScrollIntent = useRef(0)
  const contentHeightRef = useRef<number | null>(null)
  const transcriptLayoutSignature = useMemo(
    () => chatHistory.map(messageLayoutSignature).join('|'),
    [chatHistory]
  )

  const markProgrammaticScroll = useCallback(() => {
    lastProgrammaticScroll.current = Date.now()
  }, [])

  const clearPendingLenisSetup = useCallback(() => {
    if (lenisSetupRafRef.current !== null) {
      cancelAnimationFrame(lenisSetupRafRef.current)
      lenisSetupRafRef.current = null
    }
  }, [])

  const destroyChatLenis = useCallback(() => {
    clearPendingLenisSetup()
    lenisRef.current?.destroy()
    lenisRef.current = null
    lenisWrapperRef.current = null
    lenisContentRef.current = null
  }, [clearPendingLenisSetup])

  const ensureChatLenis = useCallback(() => {
    if (
      !ENABLE_CHAT_LENIS ||
      typeof window === 'undefined' ||
      typeof ResizeObserver === 'undefined'
    ) {
      return
    }

    const wrapper = scrollContainerRef.current
    const content = scrollContentElementRef.current
    if (!wrapper || !content) {
      return
    }

    if (
      lenisRef.current &&
      lenisWrapperRef.current === wrapper &&
      lenisContentRef.current === content
    ) {
      lenisRef.current.resize()
      return
    }

    destroyChatLenis()
    lenisRef.current = new Lenis({
      wrapper,
      content,
      eventsTarget: wrapper,
      smoothWheel: true,
      syncTouch: false,
      lerp: 0.1,
      autoRaf: true,
      allowNestedScroll: true,
    })
    lenisWrapperRef.current = wrapper
    lenisContentRef.current = content
  }, [destroyChatLenis])

  const scheduleChatLenisSetup = useCallback(() => {
    if (!ENABLE_CHAT_LENIS || typeof window === 'undefined') {
      return
    }

    clearPendingLenisSetup()
    lenisSetupRafRef.current = window.requestAnimationFrame(() => {
      lenisSetupRafRef.current = null
      ensureChatLenis()
    })
  }, [clearPendingLenisSetup, ensureChatLenis])

  const clearTailSpacer = useCallback(() => {
    if (tailSpacerRef.current) {
      tailSpacerRef.current.style.height = '0px'
    }
  }, [])

  const clearPendingFollow = useCallback(() => {
    if (pendingFollowRaf.current !== null) {
      cancelAnimationFrame(pendingFollowRaf.current)
      pendingFollowRaf.current = null
    }
  }, [])

  const scrollContainerTo = useCallback(
    (container: HTMLElement, top: number, behavior: ScrollBehavior) => {
      const lenis = lenisRef.current
      if (lenis && lenisWrapperRef.current === container) {
        lenis.scrollTo(top, {
          immediate: behavior !== 'smooth',
          force: true,
          duration: behavior === 'smooth' ? 0.45 : undefined,
        })
        return
      }

      container.scrollTo({ top, behavior })
    },
    []
  )

  const scrollContainerToBottom = useCallback(
    (behavior: ScrollBehavior): boolean => {
      const container = scrollContainerRef.current
      if (!container) {
        return false
      }

      clearTailSpacer()
      scrollContainerTo(container, maxScrollTopFor(container), behavior)
      markProgrammaticScroll()
      return true
    },
    [clearTailSpacer, markProgrammaticScroll, scrollContainerTo]
  )

  const scrollActiveTurnIntoView = useCallback(
    (behavior: ScrollBehavior): boolean => {
      const container = scrollContainerRef.current
      const activeMessage = activeMessageRef.current
      if (!container || !activeMessage) {
        return false
      }

      const containerRect = container.getBoundingClientRect()
      const activeRect = activeMessage.getBoundingClientRect()
      const activeContentTop = activeRect.top - containerRect.top + container.scrollTop
      const targetTop = Math.max(activeContentTop - ACTIVE_TURN_TOP_OFFSET_PX, 0)
      const tailSpacer = tailSpacerRef.current
      const currentTailSpacerHeight = tailSpacerHeightFor(tailSpacer)
      const baseScrollHeight = container.scrollHeight - currentTailSpacerHeight
      const requiredTailSpacerHeight = Math.max(
        0,
        Math.ceil(targetTop + container.clientHeight - baseScrollHeight)
      )
      if (tailSpacer) {
        tailSpacer.style.height = `${requiredTailSpacerHeight}px`
      }

      const effectiveMaxScrollTop = Math.max(
        0,
        baseScrollHeight + requiredTailSpacerHeight - container.clientHeight
      )
      scrollContainerTo(container, Math.min(targetTop, effectiveMaxScrollTop), behavior)
      markProgrammaticScroll()
      return true
    },
    [markProgrammaticScroll, scrollContainerTo]
  )

  const followCurrentMode = useCallback(
    (behavior: ScrollBehavior): boolean => {
      if (followModeRef.current === 'active-turn') {
        return scrollActiveTurnIntoView(behavior)
      }
      if (followModeRef.current === 'bottom') {
        return scrollContainerToBottom(behavior)
      }
      return true
    },
    [scrollActiveTurnIntoView, scrollContainerToBottom]
  )

  const scheduleFollow = useCallback(
    (behavior: ScrollBehavior, remainingFrames = FOLLOW_RETRY_FRAMES) => {
      clearPendingFollow()

      const run = (framesLeft: number) => {
        const didScroll = followCurrentMode(behavior)
        if (didScroll) {
          return
        }

        if (framesLeft <= 0) {
          if (followModeRef.current === 'bottom') {
            messagesEndRef.current?.scrollIntoView({ behavior: 'auto', block: 'end' })
          }
          return
        }

        pendingFollowRaf.current = requestAnimationFrame(() => {
          pendingFollowRaf.current = null
          run(framesLeft - 1)
        })
      }

      run(remainingFrames)
    },
    [clearPendingFollow, followCurrentMode]
  )

  const requestScrollToActiveMessage = useCallback(() => {
    followModeRef.current = 'active-turn'
  }, [])

  const markUserScrollIntent = useCallback(() => {
    lastUserScrollIntent.current = Date.now()
  }, [])

  const isActiveTurnStillPinned = useCallback((): boolean => {
    const container = scrollContainerRef.current
    const activeMessage = activeMessageRef.current
    if (!container || !activeMessage) {
      return false
    }

    const containerTop = container.getBoundingClientRect().top
    const activeTop = activeMessage.getBoundingClientRect().top
    const distanceFromPinnedOffset = Math.abs(activeTop - containerTop - ACTIVE_TURN_TOP_OFFSET_PX)
    return distanceFromPinnedOffset <= ACTIVE_TURN_TOP_OFFSET_PX
  }, [])

  const handleScroll = useCallback(() => {
    if (Date.now() - lastProgrammaticScroll.current < PROGRAMMATIC_SCROLL_GUARD_MS) {
      return
    }

    const container = scrollContainerRef.current
    if (!container) {
      return
    }

    const hasRecentUserIntent =
      Date.now() - lastUserScrollIntent.current < USER_SCROLL_INTENT_WINDOW_MS

    if (!hasRecentUserIntent) {
      return
    }

    if (isAtBottom(container)) {
      followModeRef.current = 'bottom'
      scrollContainerToBottom('auto')
      return
    }

    if (followModeRef.current === 'active-turn' && isActiveTurnStillPinned()) {
      scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
      return
    }

    followModeRef.current = 'paused'
    clearPendingFollow()
    clearTailSpacer()
  }, [
    clearPendingFollow,
    clearTailSpacer,
    isActiveTurnStillPinned,
    scheduleFollow,
    scrollContainerToBottom,
  ])

  const scrollTranscriptToBottom = useCallback(() => {
    followModeRef.current = 'bottom'
    clearPendingFollow()
    scrollContainerToBottom('auto')
    window.setTimeout(() => {
      scrollContainerToBottom('auto')
    }, 100)
  }, [clearPendingFollow, scrollContainerToBottom])

  const handleContentResize = useCallback(
    (height: number) => {
      const previousHeight = contentHeightRef.current
      contentHeightRef.current = height
      if (previousHeight === null || previousHeight === height) {
        return
      }

      const container = scrollContainerRef.current
      if (!container) {
        return
      }

      lenisRef.current?.resize()

      if (followModeRef.current === 'bottom' || followModeRef.current === 'active-turn') {
        scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
        return
      }

      if (isAtBottom(container)) {
        followModeRef.current = 'bottom'
        scrollContainerToBottom('auto')
      }
    },
    [scheduleFollow, scrollContainerToBottom]
  )

  const scrollContentRef = useCallback<RefCallback<HTMLDivElement>>(
    (node) => {
      resizeObserverRef.current?.disconnect()
      resizeObserverRef.current = null
      scrollContentElementRef.current = node
      contentHeightRef.current = null

      if (!node || typeof ResizeObserver === 'undefined') {
        destroyChatLenis()
        return
      }

      contentHeightRef.current = node.getBoundingClientRect().height
      const observer = new ResizeObserver(([entry]) => {
        if (!entry) {
          return
        }
        handleContentResize(entry.contentRect.height)
      })
      observer.observe(node)
      resizeObserverRef.current = observer
      scheduleChatLenisSetup()
    },
    [destroyChatLenis, handleContentResize, scheduleChatLenisSetup]
  )

  /** Follow transcript updates while sticky mode is active; ResizeObserver covers non-state layout changes. */
  useLayoutEffect(() => {
    void transcriptLayoutSignature
    void chatHistory.length

    if (followModeRef.current === 'paused') {
      return
    }

    scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
  }, [transcriptLayoutSignature, scheduleFollow, chatHistory.length])
  // NOTE: `isProcessing` omitted from deps — it only caused extra layout passes when the stream
  // flipped to idle while the transcript signature also updated a moment later (duplicate follow).

  useEffect(
    () => () => {
      clearPendingFollow()
      resizeObserverRef.current?.disconnect()
      resizeObserverRef.current = null
      destroyChatLenis()
    },
    [clearPendingFollow, destroyChatLenis]
  )

  return {
    activeMessageRef,
    scrollContainerRef,
    scrollContentRef,
    messagesEndRef,
    tailSpacerRef,
    handleScroll,
    handleUserScrollIntent: markUserScrollIntent,
    requestScrollToActiveMessage,
    scrollTranscriptToBottom,
  }
}
