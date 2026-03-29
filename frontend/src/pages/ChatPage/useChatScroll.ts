import { useCallback, useEffect, useRef, type RefObject } from 'react'

interface UseChatScrollOptions {
  chatHistory: readonly unknown[]
  isProcessing: boolean
}

interface UseChatScrollResult {
  scrollContainerRef: RefObject<HTMLDivElement | null>
  messagesEndRef: RefObject<HTMLDivElement | null>
  handleScroll: () => void
  requestScrollToUserMessage: () => void
  scrollTranscriptToTop: () => void
}

export function useChatScroll({
  chatHistory,
  isProcessing,
}: UseChatScrollOptions): UseChatScrollResult {
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const scrollToUserMessage = useRef(false)
  const isNearBottom = useRef(true)
  const lastProgrammaticScroll = useRef(0)

  const requestScrollToUserMessage = useCallback(() => {
    scrollToUserMessage.current = true
  }, [])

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
    const shouldScroll =
      scrollToUserMessage.current || (isProcessing && isNearBottom.current)

    if (!shouldScroll) {
      return
    }

    if (scrollToUserMessage.current) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
      scrollToUserMessage.current = false
      return
    }

    const container = scrollContainerRef.current
    if (!container) {
      return
    }

    container.scrollTop = container.scrollHeight
    lastProgrammaticScroll.current = Date.now()
    isNearBottom.current = true
  }, [chatHistory, isProcessing])

  return {
    scrollContainerRef,
    messagesEndRef,
    handleScroll,
    requestScrollToUserMessage,
    scrollTranscriptToTop,
  }
}
