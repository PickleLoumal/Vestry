import Lenis from 'lenis'
import 'lenis/dist/lenis.css'
import {
  APP_SIDEBAR_RESIZE_END_EVENT,
  isAppSidebarResizing,
} from '@/components/layout/appSidebarResizeLifecycle'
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

export const ACTIVE_TURN_TOP_OFFSET_PX = 48
/** Set on the scroll container while a user turn is anchored; DOM-side gate for external spacer writers. */
export const ANCHOR_ACTIVE_DATA_ATTR = 'data-chat-anchor-active'
export const ACTIVE_TURN_ANCHOR_SELECTOR = '[data-chat-active-turn-anchor]'
export const TAIL_SPACER_SELECTOR = '[data-chat-tail-spacer]'
const FOLLOW_SCROLL_EPSILON_PX = 1
const PROGRAMMATIC_SCROLL_GUARD_MS = 150
const FOLLOW_RETRY_FRAMES = 8
const RESUME_SCROLL_THRESHOLD_PX = 10
const USER_SCROLL_INTENT_WINDOW_MS = 900
const ENABLE_CHAT_LENIS = import.meta.env.MODE !== 'test'

const arrayLength = (value: unknown): number => (Array.isArray(value) ? value.length : 0)

const objectKeyCount = (value: unknown): number =>
  value && typeof value === 'object' && !Array.isArray(value) ? Object.keys(value).length : 0

const stringValue = (value: unknown): string => (typeof value === 'string' ? value : '')

const objectValue = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null

const objectString = (value: unknown, key: string): string =>
  stringValue(objectValue(value)?.[key])

const runTimelineLayoutSignature = (value: unknown): string => {
  if (!Array.isArray(value)) {
    return '0'
  }

  return [
    value.length,
    ...value.map((rawItem) => {
      const item = objectValue(rawItem)
      const kind = stringValue(item?.kind)
      if (kind === 'commentary') {
        return [kind, stringValue(item?.itemId), stringValue(item?.text).length].join(':')
      }
      if (kind === 'tool' || kind === 'activity') {
        const step = objectValue(item?.step)
        const metadata = objectValue(step?.metadata)
        const display = objectValue(metadata?.display)
        return [
          kind,
          kind === 'tool' ? stringValue(item?.callId) : stringValue(item?.itemId),
          stringValue(step?.action),
          stringValue(display?.state),
          stringValue(metadata?.summary).length,
        ].join(':')
      }
      return kind
    }),
  ].join(',')
}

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

interface AnchorScrollGeometry {
  /** Scroll offset (content space) that pins the anchor near the top. */
  targetTop: number
  /** Tail spacer height that makes targetTop exactly the max scroll point. */
  requiredTailSpacerHeight: number
  effectiveMaxScrollTop: number
}

/**
 * Single source of truth for the anchor ("pin user turn near top") geometry.
 * Absolute math only — incremental delta adjustments drift and lose the scroll
 * bound when clamped, so every spacer writer must go through this.
 */
export const computeAnchorScrollGeometry = (
  container: HTMLElement,
  anchor: HTMLElement,
  tailSpacer: HTMLElement | null
): AnchorScrollGeometry => {
  const containerRect = container.getBoundingClientRect()
  const anchorRect = anchor.getBoundingClientRect()
  const anchorContentTop = anchorRect.top - containerRect.top + container.scrollTop
  const targetTop = Math.max(anchorContentTop - ACTIVE_TURN_TOP_OFFSET_PX, 0)

  const currentTailSpacerHeight = tailSpacerHeightFor(tailSpacer)
  const baseScrollHeight = container.scrollHeight - currentTailSpacerHeight
  const requiredTailSpacerHeight = Math.max(
    0,
    Math.ceil(targetTop + container.clientHeight - baseScrollHeight)
  )
  const effectiveMaxScrollTop = Math.max(
    0,
    baseScrollHeight + requiredTailSpacerHeight - container.clientHeight
  )
  return { targetTop, requiredTailSpacerHeight, effectiveMaxScrollTop }
}

/**
 * DOM-based anchor spacer sync for writers outside the hook (e.g. the thinking
 * block's expand/collapse compensation). No-ops unless the hook marked the
 * container as anchor-active.
 */
export const syncAnchorTailSpacerDom = (container: HTMLElement) => {
  if (container.getAttribute(ANCHOR_ACTIVE_DATA_ATTR) !== 'true') {
    return
  }
  const anchor = container.querySelector(ACTIVE_TURN_ANCHOR_SELECTOR) as HTMLElement | null
  const tailSpacer = container.querySelector(TAIL_SPACER_SELECTOR) as HTMLElement | null
  if (!anchor || !tailSpacer) {
    return
  }
  const { requiredTailSpacerHeight } = computeAnchorScrollGeometry(container, anchor, tailSpacer)
  tailSpacer.style.height = `${requiredTailSpacerHeight}px`
}

interface LatestUserTurn {
  key: string
  /** True when the turn has no settled reply yet (just sent / still streaming). */
  inFlight: boolean
}

/**
 * Latest user turn derived straight from the transcript. Anchor activation is
 * keyed off this instead of isProcessing edge transitions — missed edges (page
 * refresh mid-run, approval pause/resume replays) used to leave the anchor
 * permanently inactive for the rest of the session.
 */
const latestUserTurnFor = (chatHistory: readonly unknown[]): LatestUserTurn | null => {
  for (let i = chatHistory.length - 1; i >= 0; i--) {
    const message = chatHistory[i]
    if (!message || typeof message !== 'object' || Array.isArray(message)) {
      continue
    }
    const m = message as Record<string, unknown>
    if (m.role !== 'user') {
      continue
    }

    let inFlight = true
    for (let j = i + 1; j < chatHistory.length; j++) {
      const reply = chatHistory[j] as Record<string, unknown> | null
      const replyStillStreaming = reply?.isLoading === true || reply?.sseComplete === false
      if (!replyStillStreaming) {
        inFlight = false
        break
      }
    }
    return { key: String(m.id), inFlight }
  }
  return null
}

export const messageLayoutSignature = (message: unknown): string => {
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
    runTimelineLayoutSignature(m.runTimeline),
    objectString(m.document, 'digest'),
    objectString(m.attribution, 'graph_hash'),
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
  /**
   * True once a user turn has been anchored ("pinned near top"). While active, the
   * tail spacer is kept in sync with the anchor so the anchor position stays the
   * scroll upper bound: it shrinks 1:1 as streamed content grows and grows back if
   * content collapses. It is never cleared abruptly (that used to collapse the
   * layout and make the pinned state "vanish" on the first user scroll).
   */
  const anchorActiveRef = useRef(false)
  /** Id of the user turn the anchor currently belongs to (null = derive on next render). */
  const anchoredTurnKeyRef = useRef<string | null>(null)
  const lastProgrammaticScroll = useRef(0)
  const pendingFollowRaf = useRef<number | null>(null)
  const lastUserScrollIntent = useRef(0)
  const contentHeightRef = useRef<number | null>(null)
  const pendingContentHeightRef = useRef<number | null>(null)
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
      autoResize: false,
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

  const setAnchorActive = useCallback((active: boolean) => {
    anchorActiveRef.current = active
    const container = scrollContainerRef.current
    if (container) {
      if (active) {
        container.setAttribute(ANCHOR_ACTIVE_DATA_ATTR, 'true')
      } else {
        container.removeAttribute(ANCHOR_ACTIVE_DATA_ATTR)
      }
    }
  }, [])

  /**
   * Size the tail spacer so the anchor position is exactly reachable as the max
   * scroll point — no more, no less. Returns the resulting scroll geometry.
   */
  const applyAnchorTailSpacer = useCallback(
    (container: HTMLElement, activeMessage: HTMLElement) => {
      const tailSpacer = tailSpacerRef.current
      const geometry = computeAnchorScrollGeometry(container, activeMessage, tailSpacer)
      if (tailSpacer) {
        tailSpacer.style.height = `${geometry.requiredTailSpacerHeight}px`
      }
      return geometry
    },
    []
  )

  /**
   * Keep the tail spacer consistent with the anchor without moving the viewport.
   * Runs on content resizes in any follow mode so the "anchor as scroll upper
   * bound" contract survives pausing, streaming growth, and thinking-block
   * expand/collapse (growing the spacer back prevents scroll clamping jumps).
   */
  const syncTailSpacerToAnchor = useCallback(() => {
    if (!anchorActiveRef.current) {
      return
    }

    const container = scrollContainerRef.current
    const activeMessage = activeMessageRef.current
    if (!container || !activeMessage) {
      return
    }

    applyAnchorTailSpacer(container, activeMessage)
    lenisRef.current?.resize()
  }, [applyAnchorTailSpacer])

  const scrollContainerToBottom = useCallback(
    (behavior: ScrollBehavior): boolean => {
      const container = scrollContainerRef.current
      if (!container) {
        return false
      }

      syncTailSpacerToAnchor()
      scrollContainerTo(container, maxScrollTopFor(container), behavior)
      markProgrammaticScroll()
      return true
    },
    [markProgrammaticScroll, scrollContainerTo, syncTailSpacerToAnchor]
  )

  const scrollActiveTurnIntoView = useCallback(
    (behavior: ScrollBehavior): boolean => {
      const container = scrollContainerRef.current
      const activeMessage = activeMessageRef.current
      if (!container || !activeMessage) {
        return false
      }

      setAnchorActive(true)
      const { targetTop, effectiveMaxScrollTop } = applyAnchorTailSpacer(container, activeMessage)
      const finalTop = Math.min(targetTop, effectiveMaxScrollTop)
      // Only issue a scroll when actually drifted — re-issuing scrollTo on every
      // streamed chunk/layout pass fought user input and caused visible jitter.
      if (Math.abs(container.scrollTop - finalTop) > FOLLOW_SCROLL_EPSILON_PX) {
        scrollContainerTo(container, finalTop, behavior)
        markProgrammaticScroll()
      }
      return true
    },
    [applyAnchorTailSpacer, markProgrammaticScroll, scrollContainerTo, setAnchorActive]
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
    setAnchorActive(true)
  }, [setAnchorActive])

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

    if (followModeRef.current === 'active-turn') {
      // While pinned, the anchor position usually *is* the max scroll point, so a
      // plain isAtBottom check here used to fire on any wheel tick and destroy the
      // anchored layout. Small movements near the pin stay in active-turn (the next
      // content update realigns); larger ones hand control to the user.
      if (isActiveTurnStillPinned()) {
        return
      }
      if (isAtBottom(container)) {
        followModeRef.current = 'bottom'
        return
      }
      followModeRef.current = 'paused'
      clearPendingFollow()
      return
    }

    if (isAtBottom(container)) {
      followModeRef.current = 'bottom'
      scrollContainerToBottom('auto')
      return
    }

    followModeRef.current = 'paused'
    clearPendingFollow()
  }, [clearPendingFollow, isActiveTurnStillPinned, scrollContainerToBottom])

  const scrollTranscriptToBottom = useCallback(() => {
    followModeRef.current = 'bottom'
    // Session switch / history restore: retire the current anchor. The declarative
    // layout effect re-derives it from whatever transcript renders next.
    setAnchorActive(false)
    anchoredTurnKeyRef.current = null
    clearPendingFollow()
    clearTailSpacer()
    scrollContainerToBottom('auto')
    window.setTimeout(() => {
      scrollContainerToBottom('auto')
    }, 100)
  }, [clearPendingFollow, clearTailSpacer, scrollContainerToBottom, setAnchorActive])

  const handleContentResize = useCallback(
    (height: number) => {
      const previousHeight = contentHeightRef.current
      contentHeightRef.current = height
      if (previousHeight === null) {
        return
      }

      if (previousHeight === height) {
        // ResizeObserver also reports width-only changes. Lenis auto-resize is
        // disabled so sidebar drags can be suspended; keep ordinary viewport
        // and container resizes correct through this coalesced observer.
        lenisRef.current?.resize()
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

      // Paused: keep the anchor spacer in sync (shrink as content grows, grow back
      // on collapse) so geometry stays stable without moving the user's viewport.
      syncTailSpacerToAnchor()
      if (isAtBottom(container)) {
        followModeRef.current = 'bottom'
        scrollContainerToBottom('auto')
      }
    },
    [scheduleFollow, scrollContainerToBottom, syncTailSpacerToAnchor]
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
        if (isAppSidebarResizing()) {
          pendingContentHeightRef.current = entry.contentRect.height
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

  useEffect(() => {
    const reconcileAfterSidebarResize = () => {
      const pendingHeight = pendingContentHeightRef.current
      pendingContentHeightRef.current = null
      if (pendingHeight == null) {
        lenisRef.current?.resize()
        return
      }
      handleContentResize(pendingHeight)
    }
    window.addEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reconcileAfterSidebarResize)
    return () =>
      window.removeEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reconcileAfterSidebarResize)
  }, [handleContentResize])

  /**
   * Follow transcript updates while sticky mode is active; ResizeObserver covers
   * non-state layout changes. The anchor itself is derived declaratively from the
   * transcript here (assistant-ui-style): a new user turn id activates the anchor
   * even when isProcessing transitions were missed (refresh mid-run, approval
   * pause/resume), and a restored session re-establishes the anchor scroll bound
   * for its last turn without forcing a pin scroll.
   */
  useLayoutEffect(() => {
    void transcriptLayoutSignature

    const latestTurn = latestUserTurnFor(chatHistory)
    if (latestTurn && latestTurn.key !== anchoredTurnKeyRef.current) {
      anchoredTurnKeyRef.current = latestTurn.key
      setAnchorActive(true)
      if (latestTurn.inFlight) {
        followModeRef.current = 'active-turn'
      } else if (followModeRef.current === 'paused') {
        followModeRef.current = 'bottom'
      }
    }

    if (followModeRef.current === 'paused') {
      // No auto-scroll while the user reads, but keep the anchor bound intact.
      syncTailSpacerToAnchor()
      return
    }

    scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
  }, [
    transcriptLayoutSignature,
    chatHistory,
    scheduleFollow,
    setAnchorActive,
    syncTailSpacerToAnchor,
  ])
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
