import { type RefObject, useCallback, useEffect, useLayoutEffect, useMemo, useRef } from 'react'

interface UseChatScrollOptions {
  chatHistory: readonly unknown[]
  isProcessing: boolean
}

interface UseChatScrollResult {
  activeMessageRef: RefObject<HTMLDivElement | null>
  scrollContainerRef: RefObject<HTMLDivElement | null>
  messagesEndRef: RefObject<HTMLDivElement | null>
  tailSpacerRef: RefObject<HTMLDivElement | null>
  handleScroll: () => void
  handleUserScrollIntent: () => void
  /** ChatGPT-style: after send, pin the current user turn near the top. */
  requestScrollToActiveMessage: () => void
  scrollTranscriptToBottom: () => void
}

const ACTIVE_TURN_TOP_OFFSET_PX = 48
const PROGRAMMATIC_SCROLL_GUARD_MS = 150
const FOLLOW_RETRY_FRAMES = 8
const RESUME_SCROLL_THRESHOLD_PX = 10
const USER_SCROLL_INTENT_WINDOW_MS = 900

const arrayLength = (value: unknown): number => (Array.isArray(value) ? value.length : 0)

const objectKeyCount = (value: unknown): number =>
  value && typeof value === 'object' && !Array.isArray(value) ? Object.keys(value).length : 0

const stringValue = (value: unknown): string => (typeof value === 'string' ? value : '')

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
  isProcessing: _isProcessing,
}: UseChatScrollOptions): UseChatScrollResult {
  const activeMessageRef = useRef<HTMLDivElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const tailSpacerRef = useRef<HTMLDivElement>(null)
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const scrollAfterSend = useRef(false)
  const shouldAutoFollow = useRef(true)
  const lastProgrammaticScroll = useRef(0)
  const pendingFollowRaf = useRef<number | null>(null)
  const pendingStabilizeRaf = useRef<number | null>(null)
  const lastUserScrollIntent = useRef(0)
  const transcriptLayoutSignature = useMemo(
    () => chatHistory.map(messageLayoutSignature).join('|'),
    [chatHistory]
  )

  const requestScrollToActiveMessage = useCallback(() => {
    scrollAfterSend.current = true
    shouldAutoFollow.current = true
  }, [])

  const markUserScrollIntent = useCallback(() => {
    lastUserScrollIntent.current = Date.now()
  }, [])

  const clearPendingFollow = useCallback(() => {
    if (pendingFollowRaf.current !== null) {
      cancelAnimationFrame(pendingFollowRaf.current)
      pendingFollowRaf.current = null
    }
    if (pendingStabilizeRaf.current !== null) {
      cancelAnimationFrame(pendingStabilizeRaf.current)
      pendingStabilizeRaf.current = null
    }
  }, [])

  const scrollContainerToBottom = useCallback((behavior: ScrollBehavior): boolean => {
    const container = scrollContainerRef.current
    if (!container) {
      return false
    }
    if (tailSpacerRef.current) {
      tailSpacerRef.current.style.height = '0px'
    }
    const targetTop = container.scrollHeight
    container.scrollTo({ top: targetTop, behavior })
    lastProgrammaticScroll.current = Date.now()
    return true
  }, [])

  const scrollActiveTurnIntoView = useCallback((behavior: ScrollBehavior): boolean => {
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
    const currentTailSpacerHeight = tailSpacer?.getBoundingClientRect().height ?? 0
    const baseScrollHeight = container.scrollHeight - currentTailSpacerHeight
    const requiredTailSpacerHeight = Math.max(
      0,
      Math.ceil(targetTop + container.clientHeight - baseScrollHeight)
    )
    if (tailSpacer) {
      tailSpacer.style.height = `${requiredTailSpacerHeight}px`
    }

    container.scrollTo({ top: targetTop, behavior })
    lastProgrammaticScroll.current = Date.now()
    return true
  }, [])

  const scheduleStabilizedActiveFollow = useCallback(() => {
    if (pendingStabilizeRaf.current !== null) {
      cancelAnimationFrame(pendingStabilizeRaf.current)
    }
    pendingStabilizeRaf.current = requestAnimationFrame(() => {
      pendingStabilizeRaf.current = null
      scrollActiveTurnIntoView('auto')
    })
  }, [scrollActiveTurnIntoView])

  const shouldPinActiveTurn = useCallback((): boolean => {
    const container = scrollContainerRef.current
    const activeMessage = activeMessageRef.current
    if (!container || !activeMessage) {
      return false
    }
    if (scrollAfterSend.current) {
      return true
    }

    const containerTop = container.getBoundingClientRect().top
    const activeTop = activeMessage.getBoundingClientRect().top
    const activeIsAboveViewport = activeTop < containerTop - RESUME_SCROLL_THRESHOLD_PX
    return !activeIsAboveViewport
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

  const scheduleFollow = useCallback(
    (behavior: ScrollBehavior, remainingFrames = FOLLOW_RETRY_FRAMES) => {
      clearPendingFollow()

      const requestedActiveTurnPin = scrollAfterSend.current
      const willPinActiveTurn = shouldPinActiveTurn()
      const didScroll = willPinActiveTurn
        ? scrollActiveTurnIntoView(behavior)
        : scrollContainerToBottom(behavior)
      if (didScroll) {
        scrollAfterSend.current = false
        if (willPinActiveTurn && requestedActiveTurnPin) {
          scheduleStabilizedActiveFollow()
        }
        return
      }

      if (remainingFrames <= 0) {
        messagesEndRef.current?.scrollIntoView({ behavior: 'auto', block: 'end' })
        scrollAfterSend.current = false
        return
      }

      pendingFollowRaf.current = requestAnimationFrame(() => {
        scheduleFollow(behavior, remainingFrames - 1)
      })
    },
    [
      clearPendingFollow,
      scheduleStabilizedActiveFollow,
      scrollActiveTurnIntoView,
      scrollContainerToBottom,
      shouldPinActiveTurn,
    ]
  )

  const handleScroll = useCallback(() => {
    if (Date.now() - lastProgrammaticScroll.current < PROGRAMMATIC_SCROLL_GUARD_MS) {
      return
    }

    const container = scrollContainerRef.current
    if (!container) {
      return
    }

    const maxScroll = container.scrollHeight - container.clientHeight
    const distanceFromBottom = maxScroll - container.scrollTop
    const hasRecentUserIntent =
      Date.now() - lastUserScrollIntent.current < USER_SCROLL_INTENT_WINDOW_MS
    const isAtResumePoint = distanceFromBottom <= RESUME_SCROLL_THRESHOLD_PX

    if (!hasRecentUserIntent) {
      return
    }

    if (isAtResumePoint) {
      shouldAutoFollow.current = true
      scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
      return
    }

    if (shouldAutoFollow.current) {
      if (isActiveTurnStillPinned()) {
        scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
        return
      }

      shouldAutoFollow.current = false
      scrollAfterSend.current = false
      // Do not clear tail spacer here: collapsing it changes scrollHeight/maxScroll and causes
      // resumeBottom ↔ pause oscillation when auto-follow toggles.
      return
    }
  }, [isActiveTurnStillPinned, scheduleFollow])

  const scrollTranscriptToBottom = useCallback(() => {
    shouldAutoFollow.current = true
    scrollAfterSend.current = false
    window.setTimeout(() => {
      scrollContainerToBottom('auto')
    }, 100)
  }, [scrollContainerToBottom])

  /** Follow transcript updates while auto-follow is on — ignore metadata-only changes like feedback votes. */
  useLayoutEffect(() => {
    // These values intentionally drive the effect even though the follow decision reads refs.
    void transcriptLayoutSignature
    void chatHistory.length
    const shouldFollow = scrollAfterSend.current || shouldAutoFollow.current

    if (!shouldFollow) {
      return
    }

    scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
  }, [transcriptLayoutSignature, scheduleFollow, chatHistory.length])
  // NOTE: `isProcessing` omitted from deps — it only caused extra layout passes when the stream
  // flipped to idle while the transcript signature also updated a moment later (duplicate scheduleFollow).

  useEffect(
    () => () => {
      clearPendingFollow()
    },
    [clearPendingFollow]
  )

  return {
    activeMessageRef,
    scrollContainerRef,
    messagesEndRef,
    tailSpacerRef,
    handleScroll,
    handleUserScrollIntent: markUserScrollIntent,
    requestScrollToActiveMessage,
    scrollTranscriptToBottom,
  }
}
