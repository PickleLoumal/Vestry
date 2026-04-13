import { type RefObject, useCallback, useEffect, useRef } from 'react'

interface UseChatScrollOptions {
  chatHistory: readonly unknown[]
  isProcessing: boolean
}

interface UseChatScrollResult {
  activeMessageRef: RefObject<HTMLDivElement | null>
  scrollContainerRef: RefObject<HTMLDivElement | null>
  messagesEndRef: RefObject<HTMLDivElement | null>
  handleScroll: () => void
  requestScrollToActiveMessage: () => void
  scrollTranscriptToTop: () => void
}

const ACTIVE_MESSAGE_TOP_OFFSET_PX = 48
const ACTIVE_MESSAGE_SCROLL_RETRY_FRAMES = 8

export function useChatScroll({
  chatHistory,
  isProcessing,
}: UseChatScrollOptions): UseChatScrollResult {
  const activeMessageRef = useRef<HTMLDivElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const scrollToActiveMessage = useRef(false)
  const isNearBottom = useRef(true)
  const lastProgrammaticScroll = useRef(0)
  const pendingActiveMessageRaf = useRef<number | null>(null)

  const requestScrollToActiveMessage = useCallback(() => {
    scrollToActiveMessage.current = true
  }, [])

  const clearPendingActiveMessageScroll = useCallback(() => {
    if (pendingActiveMessageRaf.current !== null) {
      cancelAnimationFrame(pendingActiveMessageRaf.current)
      pendingActiveMessageRaf.current = null
    }
  }, [])

  const scrollActiveMessageIntoView = useCallback((behavior: ScrollBehavior): boolean => {
    const container = scrollContainerRef.current
    const activeMessage = activeMessageRef.current
    if (!container || !activeMessage) {
      return false
    }

    const targetTop = Math.max(activeMessage.offsetTop - ACTIVE_MESSAGE_TOP_OFFSET_PX, 0)
    container.scrollTo({ top: targetTop, behavior })
    lastProgrammaticScroll.current = Date.now()
    isNearBottom.current = true
    return true
  }, [])

  const scheduleActiveMessageScroll = useCallback(
    (behavior: ScrollBehavior, remainingFrames = ACTIVE_MESSAGE_SCROLL_RETRY_FRAMES) => {
      clearPendingActiveMessageScroll()

      if (scrollActiveMessageIntoView(behavior)) {
        scrollToActiveMessage.current = false
        return
      }

      if (remainingFrames <= 0) {
        messagesEndRef.current?.scrollIntoView({ behavior })
        scrollToActiveMessage.current = false
        return
      }

      pendingActiveMessageRaf.current = requestAnimationFrame(() => {
        scheduleActiveMessageScroll(behavior, remainingFrames - 1)
      })
    },
    [clearPendingActiveMessageScroll, scrollActiveMessageIntoView]
  )

  const handleScroll = useCallback(() => {
    // Ignore scroll events caused by our own programmatic scrolling.
    if (Date.now() - lastProgrammaticScroll.current < 150) return

    const container = scrollContainerRef.current
    if (!container) return

    const threshold = 150
    isNearBottom.current =
      container.scrollHeight - container.scrollTop - container.clientHeight < threshold
  }, [])

  const scrollTranscriptToTop = useCallback(() => {
    window.setTimeout(() => {
      scrollContainerRef.current?.scrollTo({ top: 0, behavior: 'smooth' })
    }, 100)
  }, [])

  useEffect(() => {
    const shouldScroll = scrollToActiveMessage.current || (isProcessing && isNearBottom.current)

    if (!shouldScroll) {
      return
    }

    if (scrollToActiveMessage.current) {
      scheduleActiveMessageScroll('smooth')
      return
    }

    const container = scrollContainerRef.current
    if (!container) {
      return
    }

    container.scrollTop = container.scrollHeight
    lastProgrammaticScroll.current = Date.now()
    isNearBottom.current = true
  }, [chatHistory, isProcessing, scheduleActiveMessageScroll])

  useEffect(() => () => clearPendingActiveMessageScroll(), [clearPendingActiveMessageScroll])

  return {
    activeMessageRef,
    scrollContainerRef,
    messagesEndRef,
    handleScroll,
    requestScrollToActiveMessage,
    scrollTranscriptToTop,
  }
}
