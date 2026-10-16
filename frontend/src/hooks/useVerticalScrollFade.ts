import { type CSSProperties, type RefObject, useCallback, useLayoutEffect, useState } from 'react'

const SCROLL_FADE_THRESHOLD_PX = 1
const SCROLL_FADE_DISTANCE = '1.5rem'

export function useVerticalScrollFade(scrollRef: RefObject<HTMLElement | null>, enabled = true) {
  const [edges, setEdges] = useState({ top: 0, bottom: 0 })
  const sync = useCallback(() => {
    const container = scrollRef.current
    const distanceFromBottom = container
      ? container.scrollHeight - container.clientHeight - container.scrollTop
      : 0
    // Grow the mask with the hidden content instead of hiding 24px after a 2px scroll.
    // Half the viewport prevents the two fades from overlapping in short panels.
    const fade = (distance: number) =>
      !enabled || !container || distance <= SCROLL_FADE_THRESHOLD_PX
        ? 0
        : Math.min(distance, container.clientHeight / 2)
    const next = {
      top: fade(container?.scrollTop ?? 0),
      bottom: fade(distanceFromBottom),
    }
    setEdges((current) =>
      current.top === next.top && current.bottom === next.bottom ? current : next
    )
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
    style: {
      '--top-fade': edges.top ? `min(${edges.top}px, ${SCROLL_FADE_DISTANCE})` : '0px',
      '--bottom-fade': edges.bottom ? `min(${edges.bottom}px, ${SCROLL_FADE_DISTANCE})` : '0px',
    } as CSSProperties,
  }
}
