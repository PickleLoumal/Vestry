import { useCallback, useEffect, useId, useRef, useState } from 'react'

const SCROLL_HOVER_RELEASE_DELAY_MS = 120
const SIDEBAR_HOVER_INTENT_DELAY_MS = 200
const SIDEBAR_HOVER_CLOSE_DELAY_MS = 100

/** Shared intent, scroll suppression and pointer bridge for sidebar previews. */
export function useSidebarHoverPreview() {
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const [dataReadyId, setDataReadyId] = useState<string | null>(null)
  const hoverIntentTimerRef = useRef<number | null>(null)
  const hoverIntentIdRef = useRef<string | null>(null)
  const hoverTargetIdRef = useRef<string | null>(null)
  const scrollHoverSuppressedRef = useRef(false)
  const scrollHoverReleaseTimerRef = useRef<number | null>(null)
  const hoverAnchorRef = useRef<HTMLElement | null>(null)
  const hoverVirtualAnchor = useRef({
    getBoundingClientRect: () => hoverAnchorRef.current?.getBoundingClientRect() ?? new DOMRect(),
  })
  const hoverCloseTimerRef = useRef<number | null>(null)
  const hoverContentRef = useRef<HTMLDivElement | null>(null)
  const hoverContentId = useId()
  const cancelHoverClose = useCallback(() => {
    if (hoverCloseTimerRef.current !== null) {
      window.clearTimeout(hoverCloseTimerRef.current)
      hoverCloseTimerRef.current = null
    }
  }, [])

  const cancelHoverIntent = useCallback(() => {
    if (hoverIntentTimerRef.current !== null) {
      window.clearTimeout(hoverIntentTimerRef.current)
      hoverIntentTimerRef.current = null
    }
    hoverIntentIdRef.current = null
  }, [])

  const dismissHover = useCallback(() => {
    cancelHoverClose()
    cancelHoverIntent()
    hoverTargetIdRef.current = null
    setHoveredId(null)
    setDataReadyId(null)
  }, [cancelHoverClose, cancelHoverIntent])

  const dismissHoverForScroll = useCallback(() => {
    scrollHoverSuppressedRef.current = true
    dismissHover()
    if (scrollHoverReleaseTimerRef.current !== null) {
      window.clearTimeout(scrollHoverReleaseTimerRef.current)
    }
    scrollHoverReleaseTimerRef.current = window.setTimeout(() => {
      scrollHoverSuppressedRef.current = false
      scrollHoverReleaseTimerRef.current = null
    }, SCROLL_HOVER_RELEASE_DELAY_MS)
  }, [dismissHover])

  useEffect(
    () => () => {
      cancelHoverClose()
      if (scrollHoverReleaseTimerRef.current !== null) {
        window.clearTimeout(scrollHoverReleaseTimerRef.current)
      }
      if (hoverIntentTimerRef.current !== null) {
        window.clearTimeout(hoverIntentTimerRef.current)
      }
    },
    [cancelHoverClose]
  )

  useEffect(() => {
    window.addEventListener('blur', dismissHover)
    return () => window.removeEventListener('blur', dismissHover)
  }, [dismissHover])

  const beginHover = (itemId: string, anchor: HTMLElement, immediate = false) => {
    if (scrollHoverSuppressedRef.current) return
    cancelHoverClose()
    hoverTargetIdRef.current = itemId
    if (!immediate && hoverIntentIdRef.current === itemId) return
    cancelHoverIntent()
    const follow = () => {
      hoverAnchorRef.current = anchor
      hoverVirtualAnchor.current = anchor
      setHoveredId(itemId)
    }
    // Codex's navigation rail updates its positioning element immediately and
    // debounces history loading independently. Keep our existing surface alive
    // across rows, while only a settled target may start a network read.
    if (hoveredId !== null || immediate) follow()
    if (hoveredId === itemId && dataReadyId === itemId) return
    hoverIntentIdRef.current = itemId
    const open = () => {
      hoverIntentTimerRef.current = null
      hoverIntentIdRef.current = null
      if (scrollHoverSuppressedRef.current || !anchor.isConnected) return
      follow()
      setDataReadyId(itemId)
    }
    if (immediate) open()
    else hoverIntentTimerRef.current = window.setTimeout(open, SIDEBAR_HOVER_INTENT_DELAY_MS)
  }

  const endHover = (itemId: string) => {
    if (hoverTargetIdRef.current !== itemId) return
    hoverTargetIdRef.current = null
    cancelHoverIntent()
    cancelHoverClose()
    hoverCloseTimerRef.current = window.setTimeout(() => {
      hoverCloseTimerRef.current = null
      dismissHover()
    }, SIDEBAR_HOVER_CLOSE_DELAY_MS)
  }

  const enterHoverContent = () => {
    cancelHoverClose()
    // Entering the surface also earns data intent, including when the pointer
    // crossed a row too quickly to finish its timer before the handoff.
    if (hoveredId && hoverAnchorRef.current) beginHover(hoveredId, hoverAnchorRef.current)
  }

  return {
    hoveredId,
    dataReadyId,
    beginHover,
    endHover,
    dismissHover,
    dismissHoverForScroll,
    cancelHoverClose,
    enterHoverContent,
    hoverAnchorRef,
    hoverVirtualAnchor,
    hoverContentRef,
    hoverContentId,
  }
}
