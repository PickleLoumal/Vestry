import { cubicBezier, useReducedMotion } from 'framer-motion'
import { useCallback, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

const DURATION = 180
const EASING = 'cubic-bezier(0, 0, 0.58, 1)'
const easeOut = cubicBezier(0, 0, 0.58, 1)
interface Playback {
  animation: Animation
  from: number
  to: number
  fromOpacity: number
  toOpacity: number
  duration: number
}
function elapsed(playback: Playback) {
  return typeof playback.animation.currentTime === 'number' ? playback.animation.currentTime : 0
}
function position(playback: Playback) {
  const progress = easeOut(Math.min(1, Math.max(0, elapsed(playback) / playback.duration)))
  return {
    height: playback.from + (playback.to - playback.from) * progress,
    opacity: playback.fromOpacity + (playback.toOpacity - playback.fromOpacity) * progress,
  }
}

/** Memory References' 180ms ease-out reveal, without Motion's global auto-height measurement pass. */
export function HeightReveal({
  open,
  id,
  children,
  className,
  keepMounted = false,
  collapsedHeight = 0,
  collapsedOpacity = 0,
}: {
  open: boolean
  id?: string
  children: ReactNode
  className?: string
  keepMounted?: boolean
  collapsedHeight?: number
  collapsedOpacity?: number
}) {
  const reduced = useReducedMotion()
  const viewport = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLDivElement>(null)
  const naturalHeight = useRef<number | null>(null)
  const playback = useRef<Playback | null>(null)
  const previousOpen = useRef(open)
  const latest = useRef({ open, keepMounted })
  latest.current = { open, keepMounted }
  const [present, setPresent] = useState(open)
  const rendered = open || keepMounted || present
  const hidden = !open && collapsedHeight === 0

  const animateTo = useCallback(
    (height: number, opacity: number, duration = DURATION) => {
      const node = viewport.current
      if (!node) return
      const previous = playback.current
      const from = previous
        ? position(previous)
        : {
            height: previousOpen.current ? (naturalHeight.current ?? height) : collapsedHeight,
            opacity: previousOpen.current ? 1 : collapsedOpacity,
          }
      playback.current = null
      previous?.animation.cancel()
      const finish = () => {
        if (!latest.current.open && !latest.current.keepMounted) setPresent(false)
      }
      if (
        reduced ||
        !node.animate ||
        duration <= 0 ||
        (from.height === height && from.opacity === opacity)
      ) {
        finish()
        return
      }
      const animation = node.animate(
        [
          { height: `${from.height}px`, opacity: from.opacity },
          { height: `${height}px`, opacity },
        ],
        { duration, easing: EASING }
      )
      const next = {
        animation,
        from: from.height,
        to: height,
        fromOpacity: from.opacity,
        toOpacity: opacity,
        duration,
      }
      playback.current = next
      animation.onfinish = () => {
        if (playback.current !== next) return
        playback.current = null
        finish()
      }
    },
    [collapsedHeight, collapsedOpacity, reduced]
  )

  useLayoutEffect(() => {
    const node = body.current
    if (!rendered || !node) {
      naturalHeight.current = null
      return
    }
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => {
      if (!entry) return
      const height = entry.borderBoxSize?.[0]?.blockSize ?? entry.contentRect.height
      naturalHeight.current = height
      const active = playback.current
      if (latest.current.open && active && active.to !== height) {
        // Late data/width changes retarget only the current reveal, never animate background additions.
        animateTo(height, 1, Math.max(0, active.duration - elapsed(active)))
      }
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [rendered, animateTo])

  useLayoutEffect(() => {
    if (open) setPresent(true)
    if (open === previousOpen.current) return
    // One local measurement for a newly mounted body; cached toggles perform no layout reads.
    if (naturalHeight.current === null && body.current)
      naturalHeight.current = body.current.offsetHeight
    animateTo(open ? (naturalHeight.current ?? 0) : collapsedHeight, open ? 1 : collapsedOpacity)
    previousOpen.current = open
  }, [open, animateTo, collapsedHeight, collapsedOpacity])

  useLayoutEffect(() => {
    if (!reduced) return
    playback.current?.animation.cancel()
    playback.current = null
    if (!open && !keepMounted) setPresent(false)
  }, [reduced, open, keepMounted])

  useLayoutEffect(
    () => () => {
      playback.current?.animation.cancel()
      playback.current = null
    },
    []
  )

  return (
    <div id={id} aria-hidden={hidden || undefined} inert={hidden} data-expanded={open}>
      {rendered && (
        <div
          ref={viewport}
          data-height-reveal=""
          className={cn('overflow-hidden', className)}
          style={{ height: open ? 'auto' : collapsedHeight, opacity: open ? 1 : collapsedOpacity }}
        >
          <div ref={body} className="flow-root [contain:layout]">
            {children}
          </div>
        </div>
      )}
    </div>
  )
}
