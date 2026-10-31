import { type CSSProperties, type RefObject, useCallback, useLayoutEffect } from 'react'

const SCROLL_FADE_THRESHOLD_PX = 1
const SCROLL_FADE_DISTANCE = '1.5rem'
const INITIAL_FADE_STYLE = { '--top-fade': '0px', '--bottom-fade': '0px' } as CSSProperties

export function useVerticalScrollFade(scrollRef: RefObject<HTMLElement | null>, enabled = true) {
  const sync = useCallback(() => {
    const container = scrollRef.current
    if (!container) return
    if (!enabled) {
      container.style.setProperty('--top-fade', '0px')
      container.style.setProperty('--bottom-fade', '0px')
      return
    }
    const distanceFromBottom = container.scrollHeight - container.clientHeight - container.scrollTop
    // Grow the mask with the hidden content instead of hiding 24px after a 2px scroll.
    // Half the viewport prevents the two fades from overlapping in short panels.
    const fade = (distance: number) =>
      !enabled || distance <= SCROLL_FADE_THRESHOLD_PX
        ? 0
        : Math.min(distance, container.clientHeight / 2)
    const next = {
      top: fade(container.scrollTop),
      bottom: fade(distanceFromBottom),
    }
    // Scroll geometry belongs to this element, not its React subtree. Keep the
    // rem cap in CSS so font-size changes retain exactly the same mask.
    for (const edge of ['top', 'bottom'] as const) {
      const value = next[edge] ? `min(${next[edge]}px, ${SCROLL_FADE_DISTANCE})` : '0px'
      const property = `--${edge}-fade`
      if (container.style.getPropertyValue(property) !== value) {
        container.style.setProperty(property, value)
      }
    }
  }, [enabled, scrollRef])

  useLayoutEffect(() => {
    sync()
    if (!enabled || !scrollRef.current) return
    const container = scrollRef.current
    const observer = new ResizeObserver(sync)
    observer.observe(container)
    if (container.firstElementChild) observer.observe(container.firstElementChild)
    return () => observer.disconnect()
  }, [enabled, scrollRef, sync])

  return {
    sync,
    style: INITIAL_FADE_STYLE,
  }
}
