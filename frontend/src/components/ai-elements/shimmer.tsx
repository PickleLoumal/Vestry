'use client'

import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { cn } from '@/lib/utils'
import type { CSSProperties, ElementType } from 'react'
import { createElement, memo, useLayoutEffect, useRef, useState } from 'react'
import './shimmer.css'

const MAX_SPREAD_PX = 72
const SWEEP_MS = 1000
const RELEASE_MS = 200
const REVEAL_END = 0.74
const fadeTiming = { duration: RELEASE_MS, easing: 'ease-out', fill: 'both' } as const

export function computeShimmerSpread(
  text: string,
  spread: number,
  maxSpread = MAX_SPREAD_PX
): number {
  return Math.min((text?.length ?? 0) * spread, maxSpread)
}

export interface TextShimmerProps {
  children: string
  as?: ElementType
  className?: string
  duration?: number
  spread?: number
  textSwapOnChange?: boolean
  cadenced?: boolean
  /** Keep the same label mounted when its activity finishes. */
  active?: boolean
  /** A generic waiting title between concrete activities. */
  activityKey?: string
  fallback?: boolean
}

type LabelTransition = { outgoing: string; mode: 'sweep' | 'fade' }

type LabelFrame = {
  activityKey?: string
  text: string
  active: boolean
  fallback: boolean
  transition: LabelTransition | null
}

function nextLabel(
  frame: LabelFrame,
  text: string,
  active: boolean,
  fallback: boolean,
  animated: boolean,
  activityKey?: string
): LabelFrame {
  let transition = frame.transition
  if (!animated) transition = null
  else if (frame.text !== text) {
    if (!frame.active && !active && !activityKey) transition = null
    else if (frame.activityKey !== activityKey || !text.startsWith(frame.text)) {
      transition = { outgoing: frame.text, mode: fallback || frame.fallback ? 'fade' : 'sweep' }
    }
  }
  if (
    frame.activityKey === activityKey &&
    frame.text === text &&
    frame.active === active &&
    frame.fallback === fallback &&
    frame.transition === transition
  )
    return frame
  return { text, active, fallback, activityKey, transition }
}

const ShimmerComponent = ({
  children,
  as: Component = 'p',
  className,
  duration = 2,
  spread = 2,
  textSwapOnChange = true,
  cadenced = false,
  active = true,
  fallback = false,
  activityKey,
}: TextShimmerProps) => {
  const inkRef = useRef<HTMLSpanElement>(null)
  const revealRef = useRef<HTMLSpanElement>(null)
  const outgoingRef = useRef<HTMLSpanElement>(null)
  const sweepNow = useRef<(() => void) | null>(null)
  const reduced = usePrefersReducedMotion()
  const [frame, setFrame] = useState<LabelFrame>({
    text: children,
    activityKey,
    active,
    fallback,
    transition: null,
  })
  const next = nextLabel(frame, children, active, fallback, textSwapOnChange && !reduced, activityKey)
  if (next !== frame) setFrame(next)

  const transition = frame.transition
  const showSweep = !reduced && (active || transition?.mode === 'sweep')
  useLayoutEffect(() => {
    const node = inkRef.current
    if (!node || !showSweep || typeof node.animate !== 'function') return
    let animation: Animation | undefined
    let nextSweep: number | undefined
    const runSweep = () => {
      window.clearTimeout(nextSweep)
      animation?.cancel()
      animation = node.animate(
        [
          { backgroundPosition: '100% center, 100% center' },
          { backgroundPosition: '0% center, 0% center' },
        ],
        {
          duration: cadenced ? SWEEP_MS : duration * 1000,
          easing: cadenced ? 'steps(48, end)' : 'linear',
          iterations: cadenced ? 1 : Number.POSITIVE_INFINITY,
        }
      )
      if (cadenced) nextSweep = window.setTimeout(runSweep, 4000)
    }
    sweepNow.current = runSweep
    if (cadenced) nextSweep = window.setTimeout(runSweep, 600)
    else runSweep()
    return () => {
      sweepNow.current = null
      window.clearTimeout(nextSweep)
      animation?.cancel()
    }
  }, [cadenced, duration, showSweep])

  useLayoutEffect(() => {
    const reveal = revealRef.current
    const outgoing = outgoingRef.current
    if (!transition || !reveal || !outgoing) return

    const settle = () =>
      setFrame((current) =>
        current.transition === transition ? { ...current, transition: null } : current
      )
    if (typeof reveal.animate !== 'function') {
      settle()
      return
    }

    // The letters stay on their baseline. Only the soft edge travels across them.
    const sweep = transition.mode === 'sweep'
    const [start, end] =
      getComputedStyle(reveal).direction === 'rtl' ? ['0% 50%', '100% 50%'] : ['100% 50%', '0% 50%']
    if (sweep && cadenced) sweepNow.current?.()
    const incoming = sweep
      ? reveal.animate(
          [
            { maskPosition: start, opacity: 0, offset: 0 },
            { opacity: 1, offset: RELEASE_MS / SWEEP_MS },
            { maskPosition: end, offset: REVEAL_END },
            { maskPosition: end, opacity: 1, offset: 1 },
          ],
          { duration: SWEEP_MS, easing: 'linear', fill: 'both' }
        )
      : reveal.animate([{ opacity: 0 }, { opacity: 1 }], fadeTiming)
    const release = outgoing.animate([{ opacity: 1 }, { opacity: 0 }], fadeTiming)
    incoming.onfinish = settle
    incoming.oncancel = settle
    return () => {
      incoming.onfinish = null
      incoming.oncancel = null
      incoming.cancel()
      release.cancel()
    }
  }, [cadenced, transition])

  const inkStyle = showSweep
    ? ({ '--spread': `${computeShimmerSpread(children, spread)}px` } as CSSProperties)
    : undefined

  return createElement(
    Component,
    { className: cn('vestry-status-label', className), 'data-status-label': '' },
    transition && (
      <span
        ref={outgoingRef}
        className="vestry-status-outgoing"
        data-status-outgoing=""
        aria-hidden
        inert
      >
        {transition.outgoing}
      </span>
    ),
    <span
      ref={revealRef}
      className="vestry-status-reveal"
      data-status-reveal={transition?.mode ?? 'steady'}
    >
      <span
        ref={inkRef}
        className={cn(
          'vestry-status-ink',
          showSweep && 'vestry-status-ink-live text-transparent',
          active && reduced && 'text-muted-foreground'
        )}
        data-status-current=""
        style={inkStyle}
      >
        {children}
      </span>
    </span>
  )
}

export const Shimmer = memo(ShimmerComponent)
