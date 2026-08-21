'use client'

import { cn } from '@/lib/utils'
import type { CSSProperties, ElementType, HTMLAttributes, Ref } from 'react'
import { createElement, memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { flushSync } from 'react-dom'

const MAX_SPREAD_PX = 72

const TEXT_SWAP_STYLE_ID = 'vestry-text-swap-transitions'

const TEXT_SWAP_STYLES = `
:root {
  --text-swap-dur: 200ms;
  --text-swap-translate-y: 8px;
  --text-swap-blur: 2px;
  --text-swap-ease: ease-out;
}

.t-text-swap {
  display: inline-block;
  transform: translateY(0);
  filter: blur(0);
  opacity: 1;
  transition:
    transform var(--text-swap-dur) var(--text-swap-ease),
    filter var(--text-swap-dur) var(--text-swap-ease),
    opacity var(--text-swap-dur) var(--text-swap-ease);
  will-change: transform, filter, opacity;
}
.t-text-swap.is-exit {
  transform: translateY(calc(var(--text-swap-translate-y) * -1));
  filter: blur(var(--text-swap-blur));
  opacity: 0;
}
.t-text-swap.is-enter-start {
  transform: translateY(var(--text-swap-translate-y));
  filter: blur(var(--text-swap-blur));
  opacity: 0;
  transition: none;
}

@media (prefers-reduced-motion: reduce) {
  .t-text-swap { transition: none !important; }
}
`

function ensureTextSwapStyles() {
  if (typeof document === 'undefined' || document.getElementById(TEXT_SWAP_STYLE_ID)) {
    return
  }
  const style = document.createElement('style')
  style.id = TEXT_SWAP_STYLE_ID
  style.textContent = TEXT_SWAP_STYLES
  document.head.appendChild(style)
}

function readSwapDurationMs(fallback: number) {
  if (typeof document === 'undefined') return fallback
  const raw = getComputedStyle(document.documentElement).getPropertyValue('--text-swap-dur').trim()
  const n = Number.parseFloat(raw)
  return Number.isFinite(n) ? n : fallback
}

function usePrefersReducedMotion() {
  const [reduced, setReduced] = useState(
    () =>
      typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  )
  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    setReduced(mq.matches)
    const onChange = () => setReduced(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])
  return reduced
}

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
  /** When true (default), cross-fade / slide the label when `children` text changes. */
  textSwapOnChange?: boolean
  /** Codex commentary cadence: 600ms delay, 1s sweep, then one sweep every 4s. */
  cadenced?: boolean
}

const ShimmerComponent = ({
  children,
  as: Component = 'p',
  className,
  duration = 2,
  spread = 2,
  textSwapOnChange = true,
  cadenced = false,
}: TextShimmerProps) => {
  const nodeRef = useRef<HTMLElement | null>(null)
  const animationRef = useRef<Animation | null>(null)
  const pendingTextRef = useRef(children)
  const [visibleText, setVisibleText] = useState(children)
  const prefersReducedMotion = usePrefersReducedMotion()

  pendingTextRef.current = children

  useEffect(() => {
    ensureTextSwapStyles()
  }, [])

  const dynamicSpread = useMemo(
    () => computeShimmerSpread(visibleText ?? '', spread),
    [visibleText, spread]
  )

  useEffect(() => {
    const node = nodeRef.current
    if (!node) return
    animationRef.current?.cancel()
    let initialDelay: number | undefined
    let interval: number | undefined
    const runSweep = () => {
      animationRef.current?.cancel()
      animationRef.current = node.animate(
        [
          { backgroundPosition: '100% center, 100% center' },
          { backgroundPosition: '0% center, 0% center' },
        ],
        {
          duration: cadenced ? 1000 : duration * 1000,
          easing: 'linear',
          iterations: cadenced ? 1 : Number.POSITIVE_INFINITY,
        }
      )
    }
    if (cadenced) {
      initialDelay = window.setTimeout(() => {
        runSweep()
        interval = window.setInterval(runSweep, 4000)
      }, 600)
    } else {
      runSweep()
    }
    return () => {
      if (initialDelay !== undefined) window.clearTimeout(initialDelay)
      if (interval !== undefined) window.clearInterval(interval)
      animationRef.current?.cancel()
      animationRef.current = null
    }
  }, [cadenced, duration, dynamicSpread])

  useLayoutEffect(() => {
    if (!textSwapOnChange || prefersReducedMotion) {
      setVisibleText(pendingTextRef.current)
      return
    }
    if (pendingTextRef.current === visibleText) {
      return
    }

    const el = nodeRef.current
    if (!el) {
      setVisibleText(pendingTextRef.current)
      return
    }

    let cancelled = false
    const dur = readSwapDurationMs(200)

    el.classList.add('is-exit')
    const tid = window.setTimeout(() => {
      if (cancelled) return
      flushSync(() => {
        setVisibleText(pendingTextRef.current)
      })
      el.classList.remove('is-exit')
      el.classList.add('is-enter-start')
      void el.offsetWidth
      el.classList.remove('is-enter-start')
    }, dur)

    return () => {
      cancelled = true
      window.clearTimeout(tid)
      el.classList.remove('is-exit', 'is-enter-start')
    }
  }, [children, prefersReducedMotion, textSwapOnChange, visibleText])

  return createElement(
    Component,
    {
      ref: nodeRef as Ref<HTMLElement>,
      className: cn(
        't-text-swap relative inline-block bg-[length:250%_100%,auto] bg-clip-text',
        '[--bg:linear-gradient(90deg,#0000_calc(50%-var(--spread)),var(--color-background),#0000_calc(50%+var(--spread)))] [background-repeat:no-repeat,padding-box]',
        className,
        'text-transparent'
      ),
      style: {
        '--spread': `${dynamicSpread}px`,
        backgroundImage:
          'var(--bg), linear-gradient(var(--color-muted-foreground), var(--color-muted-foreground))',
        backgroundPosition: '100% center, 100% center',
      } as CSSProperties,
    } satisfies HTMLAttributes<HTMLElement> & { ref: Ref<HTMLElement> },
    visibleText
  )
}

export const Shimmer = memo(ShimmerComponent)
