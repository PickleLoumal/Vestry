import { animate, type AnimationPlaybackControls } from 'framer-motion'
import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from 'react'

const ROW_HEIGHT = 44
const OVERSCAN = 3

/** Window against the existing page scrollport: no extra scrollbar or shorter list. */
export function useTransactionWindow(
  ref: RefObject<HTMLUListElement | null>,
  count: number,
  activeIndex: number | undefined,
  preview = false
) {
  const virtual = count > 30
  const [range, setRange] = useState({ start: 0, end: 24, first: 0, last: 21 })
  const currentRange = useRef(range)
  const owner = useRef<HTMLElement | null>(null)
  const scrollAnimation = useRef<AnimationPlaybackControls | null>(null)
  useLayoutEffect(() => {
    const list = ref.current
    if (!list || !virtual || preview) return
    const scrollport = list.closest<HTMLElement>('[data-overview-scroll]')
    owner.current = scrollport
    const target = scrollport ?? window
    let frame = 0
    const update = () => {
      frame = 0
      if (list.closest('[inert]')) return
      const bounds = list.getBoundingClientRect()
      const viewport = scrollport?.getBoundingClientRect()
      const top = viewport?.top ?? 0
      const bottom = viewport?.bottom || window.innerHeight
      const first = Math.max(0, Math.min(count, Math.floor((top - bounds.top) / ROW_HEIGHT)))
      const last = Math.max(first, Math.min(count, Math.ceil((bottom - bounds.top) / ROW_HEIGHT)))
      const next = {
        start: Math.max(0, first - OVERSCAN),
        end: Math.min(count, last + OVERSCAN),
        first,
        last,
      }
      const previous = currentRange.current
      if (
        previous.start === next.start &&
        previous.end === next.end &&
        previous.first === first &&
        previous.last === last
      )
        return
      currentRange.current = next
      setRange(next)
    }
    const schedule = () => {
      if (list.closest('[inert]')) {
        cancelAnimationFrame(frame)
        frame = 0
        return
      }
      if (!frame) frame = requestAnimationFrame(update)
    }
    const interrupt = () => scrollAnimation.current?.stop()
    target.addEventListener('scroll', schedule, { passive: true })
    target.addEventListener('wheel', interrupt, { passive: true })
    target.addEventListener('pointerdown', interrupt)
    window.addEventListener('resize', schedule)
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(schedule)
    if (scrollport) observer?.observe(scrollport)
    const page = list.closest<HTMLElement>('main') ?? list.closest<HTMLElement>('section')
    if (page) observer?.observe(page)
    const visibility = new MutationObserver(schedule)
    // Both the Show more reveal and the enclosing day can hide a retained list.
    // Observing only the nearest reveal misses reopening the outer day.
    for (
      let disclosure = list.closest('[data-expanded]');
      disclosure;
      disclosure = disclosure.parentElement?.closest('[data-expanded]') ?? null
    ) {
      visibility.observe(disclosure, { attributes: true, attributeFilter: ['data-expanded'] })
    }
    update()
    return () => {
      cancelAnimationFrame(frame)
      scrollAnimation.current?.stop()
      observer?.disconnect()
      visibility.disconnect()
      target.removeEventListener('scroll', schedule)
      target.removeEventListener('wheel', interrupt)
      target.removeEventListener('pointerdown', interrupt)
      window.removeEventListener('resize', schedule)
    }
  }, [count, ref, virtual, preview])
  const scrollToActive = useCallback(() => {
    const list = ref.current
    if (!list || activeIndex === undefined) return
    const scrollport = owner.current
    const bounds = list.getBoundingClientRect()
    const viewport = scrollport?.getBoundingClientRect()
    const current = scrollport?.scrollTop ?? window.scrollY
    const height = scrollport?.clientHeight || window.innerHeight
    const target = Math.max(
      0,
      current +
        bounds.top -
        (viewport?.top ?? 0) +
        activeIndex * ROW_HEIGHT -
        (height - ROW_HEIGHT) / 2
    )
    const write = (value: number) => {
      if (scrollport) scrollport.scrollTop = value
      else window.scrollTo({ top: value })
    }
    scrollAnimation.current?.stop()
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      write(target)
      return
    }
    scrollAnimation.current = animate(current, target, {
      type: 'spring',
      stiffness: 280,
      damping: 30,
      restDelta: 0.5,
      onUpdate: write,
    })
  }, [activeIndex, ref])
  return {
    virtual,
    start: virtual && !preview ? Math.min(range.start, count) : 0,
    end: virtual ? Math.min(preview ? 3 + OVERSCAN : range.end, count) : count,
    activeOutsideViewport:
      virtual &&
      !preview &&
      activeIndex !== undefined &&
      (activeIndex < range.first || activeIndex >= range.last),
    scrollToActive,
  }
}
