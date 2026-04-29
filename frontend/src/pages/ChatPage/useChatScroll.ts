import { type RefObject, useCallback, useEffect, useLayoutEffect, useRef } from 'react'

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

export function useChatScroll({
  chatHistory,
  isProcessing,
}: UseChatScrollOptions): UseChatScrollResult {
  const activeMessageRef = useRef<HTMLDivElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const tailSpacerRef = useRef<HTMLDivElement>(null)
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const scrollAfterSend = useRef(false)
  const shouldAutoFollow = useRef(true)
  const isProcessingRef = useRef(isProcessing)
  const lastProgrammaticScroll = useRef(0)
  const pendingFollowRaf = useRef<number | null>(null)
  const lastUserScrollIntent = useRef(0)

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

  const scheduleFollow = useCallback(
    (behavior: ScrollBehavior, remainingFrames = FOLLOW_RETRY_FRAMES) => {
      clearPendingFollow()

      const didScroll = activeMessageRef.current
        ? scrollActiveTurnIntoView(behavior)
        : scrollContainerToBottom(behavior)
      if (didScroll) {
        scrollAfterSend.current = false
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
    [clearPendingFollow, scrollActiveTurnIntoView, scrollContainerToBottom]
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
    const hasRecentUserIntent = Date.now() - lastUserScrollIntent.current < USER_SCROLL_INTENT_WINDOW_MS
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
      shouldAutoFollow.current = false
      scrollAfterSend.current = false
      // Do not clear tail spacer here: collapsing it changes scrollHeight/maxScroll and causes
      // resumeBottom ↔ pause oscillation when auto-follow toggles.
      return
    }
  }, [scheduleFollow])

  const scrollTranscriptToBottom = useCallback(() => {
    shouldAutoFollow.current = true
    scrollAfterSend.current = false
    window.setTimeout(() => {
      scrollContainerToBottom('auto')
    }, 100)
  }, [scrollContainerToBottom])

  /** Follow transcript updates while auto-follow is on — driven only by conversation/stream state. */
  useLayoutEffect(() => {
    isProcessingRef.current = isProcessing
    const shouldFollow = scrollAfterSend.current || shouldAutoFollow.current

    if (!shouldFollow) {
      return
    }

    scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
  }, [chatHistory, isProcessing, scheduleFollow])

  useEffect(() => () => clearPendingFollow(), [clearPendingFollow])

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
