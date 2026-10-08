import { cn } from '@/lib/utils'
import type { CSSProperties, ReactNode } from 'react'
import { useLayoutEffect, useRef, useState } from 'react'

/** Read overflowing titles once on hover; retain one complete accessible text node. */
export function SidebarTitle({
  children,
  className,
  animate = true,
  onOverflowChange,
  renderText,
}: {
  children: string
  className?: string
  animate?: boolean
  onOverflowChange?: (overflowing: boolean) => void
  renderText?: (text: string) => ReactNode
}) {
  const ref = useRef<HTMLSpanElement>(null)
  const trackRef = useRef<HTMLSpanElement>(null)
  const overflowCallbackRef = useRef(onOverflowChange)
  const [metrics, setMetrics] = useState({ distance: 0, duration: 0 })
  useLayoutEffect(() => {
    overflowCallbackRef.current = onOverflowChange
  }, [onOverflowChange])
  // biome-ignore lint/correctness/useExhaustiveDependencies: text changes can overflow without resizing the flex box.
  useLayoutEffect(() => {
    const element = ref.current
    const track = trackRef.current
    if (!element || !track) return
    const measure = () => {
      const distance = Math.max(0, track.scrollWidth - element.clientWidth)
      const fontSize = Number.parseFloat(getComputedStyle(element).fontSize) || 13
      const duration = distance / (fontSize * 2)
      setMetrics((current) =>
        current.distance === distance && current.duration === duration
          ? current
          : { distance, duration }
      )
      overflowCallbackRef.current?.(distance > 1)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    observer.observe(track)
    return () => observer.disconnect()
  }, [children])
  return (
    <span
      ref={ref}
      className={cn('sidebar-title', className)}
      data-overflowing={metrics.distance > 1}
      data-marquee-enabled={animate}
      style={
        {
          '--sidebar-title-distance': `${metrics.distance}px`,
          '--sidebar-title-duration': `${metrics.duration}s`,
        } as CSSProperties
      }
    >
      <span key={children} ref={trackRef} className="sidebar-title-track">
        {renderText ? renderText(children) : children}
      </span>
    </span>
  )
}
