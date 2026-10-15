import { type CSSProperties, type RefObject, useCallback, useLayoutEffect, useState } from 'react'

const SCROLL_FADE_THRESHOLD_PX = 1
const SCROLL_FADE_DISTANCE = '1.5rem'

export function useVerticalScrollFade(scrollRef: RefObject<HTMLElement | null>, enabled = true) {
  const [edges, setEdges] = useState({ top: false, bottom: false })
  const sync = useCallback(() => {
    const container = scrollRef.current
    if (!enabled || !container) return
    const distanceFromBottom = container.scrollHeight - container.clientHeight - container.scrollTop
    const next = {
      top: container.scrollTop > SCROLL_FADE_THRESHOLD_PX,
      bottom: distanceFromBottom > SCROLL_FADE_THRESHOLD_PX,
    }
    setEdges((current) =>
      current.top === next.top && current.bottom === next.bottom ? current : next
    )
  }, [enabled, scrollRef])

  useLayoutEffect(() => {
    if (!enabled || !scrollRef.current) return
    const container = scrollRef.current
    sync()
    const observer = new ResizeObserver(sync)
    observer.observe(container)
    if (container.firstElementChild) observer.observe(container.firstElementChild)
    return () => observer.disconnect()
  }, [enabled, scrollRef, sync])

  return {
    sync,
    style: {
      '--top-fade': edges.top ? SCROLL_FADE_DISTANCE : '0px',
      '--bottom-fade': edges.bottom ? SCROLL_FADE_DISTANCE : '0px',
    } as CSSProperties,
  }
}
