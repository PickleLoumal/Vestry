import { cn } from '@/lib/utils'
import type { CSSProperties, ReactNode } from 'react'
import { useLayoutEffect, useRef, useState } from 'react'
import './sidebar-title-marquee.css'

// Codex dRo/fRo/pRo: 350ms rest followed by sampled cubic-bezier(.49,.6,.7,1).
function scrollTiming(travelSeconds: number) {
  const duration = 0.35 + travelSeconds
  const point = (value: number, time: number) =>
    `${value.toFixed(4)} ${((time / duration) * 100).toFixed(4)}%`
  return `linear(${[point(0, 0), ...Array.from({ length: 33 }, (_, index) => {
    const t = index / 32
    const s = 3 * (1 - t) ** 2 * t
    const c = 3 * (1 - t) * t ** 2
    const end = t ** 3
    return point(s * 0.6 + c + end, 0.35 + travelSeconds * (s * 0.49 + c * 0.7 + end))
  })].join(', ')})`
}

/** Source-owned viewport → clip → track → content; one accessible title. */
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
  const contentRef = useRef<HTMLSpanElement>(null)
  const overflowCallbackRef = useRef(onOverflowChange)
  const [metrics, setMetrics] = useState({ distance: 0, duration: 0 })
  useLayoutEffect(() => {
    overflowCallbackRef.current = onOverflowChange
  }, [onOverflowChange])
  // biome-ignore lint/correctness/useExhaustiveDependencies: text changes can overflow without resizing the flex box.
  useLayoutEffect(() => {
    const element = ref.current
    const track = trackRef.current
    const content = contentRef.current
    if (!element || !track || !content) return
    const measure = () => {
      if (element.checkVisibility?.({ contentVisibilityAuto: true }) === false) return
      const contentWidth = content.getBoundingClientRect().width || content.scrollWidth
      const viewportWidth = element.getBoundingClientRect().width || element.clientWidth
      const distance = viewportWidth > 0 ? Math.max(0, contentWidth - viewportWidth) : 0
      const fontSize = Number.parseFloat(getComputedStyle(content).fontSize) || 13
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
    observer.observe(content)
    return () => observer.disconnect()
  }, [children])
  return (
    <span
      ref={ref}
      className={cn(
        'sidebar-title _viewport_a3okg_1 _stopAtEnd_a3okg_73',
        animate && '_animateOnGroupHover_a3okg_67',
        className
      )}
      data-overflowing={metrics.distance > 1}
      data-marquee-enabled={animate}
      data-marquee-text
      data-marquee-overflowing={metrics.distance > 1 || undefined}
      data-marquee-animatable={metrics.distance > 1 || undefined}
    >
      <span
        className={cn('sidebar-title-clip _clipViewport_a3okg_20', metrics.distance > 1 && '_overflowingViewport_a3okg_40')}
        style={metrics.distance > 1 ? {
          '--marquee-scroll-distance': `${metrics.distance}px`,
          '--marquee-duration': `${(0.35 + metrics.duration).toFixed(3)}s`,
          '--marquee-scroll-timing': scrollTiming(metrics.duration),
        } as CSSProperties : undefined}
      >
        <span ref={trackRef} className={cn('sidebar-title-track _track_a3okg_28', metrics.distance > 1 && '_scrolling_a3okg_66')}>
          <span ref={contentRef} className="_content_a3okg_35" data-marquee-content>
            {renderText ? renderText(children) : children}
          </span>
        </span>
      </span>
    </span>
  )
}
