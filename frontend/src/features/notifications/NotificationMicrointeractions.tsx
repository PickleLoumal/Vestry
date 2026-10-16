import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { AnimatePresence, motion } from 'motion/react'
import { useId, useLayoutEffect, useRef, useState } from 'react'
import { advanceNotificationCountSpring } from './notificationGroupSpring'

// Source provenance and parameter boundaries: linear-inbox-motion.md.
export function NotificationUnreadDot({ unread }: { unread: boolean }) {
  const reducedMotion = usePrefersReducedMotion()
  return (
    <>
      <span className="sr-only">{unread ? 'Unread' : 'Read'}</span>
      <AnimatePresence initial={false}>
        {unread && (
          <motion.span
            key="unread"
            aria-hidden="true"
            className="inline-flex shrink-0 items-center justify-center"
            initial={{ width: 0, opacity: 0, scale: 0.4, marginRight: 0 }}
            animate={{ height: 8, width: 8, opacity: 1, scale: 1, marginRight: 6 }}
            exit={{ height: 0, width: 0, opacity: 0, scale: 0.4, marginRight: 0 }}
            transition={reducedMotion ? { duration: 0 } : undefined}
          >
            <span className="size-2 shrink-0 rounded-full bg-blue-ink" />
          </motion.span>
        )}
      </AnimatePresence>
    </>
  )
}

function NotificationGroupCount({ count, open }: { count: number; open: boolean }) {
  const reducedMotion = usePrefersReducedMotion()
  const outer = useRef<HTMLSpanElement>(null)
  const inner = useRef<HTMLSpanElement>(null)
  const spring = useRef({ position: open ? 1 : 0, velocity: 0 })
  const [present, setPresent] = useState(open)

  useLayoutEffect(() => {
    const container = outer.current
    const content = inner.current
    if (!container || !content) return
    if (open) setPresent(true)
    let width = content.getBoundingClientRect().width
    let frame = 0
    let lastTime = 0
    const target = Number(open)
    const apply = () => {
      const value = spring.current.position
      container.style.width = value === 1 ? 'auto' : `${width * value}px`
      container.style.opacity = String(value)
    }
    const observer =
      typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(() => {
            width = content.getBoundingClientRect().width
            apply()
          })
    observer?.observe(content)
    const finish = () => {
      spring.current = { position: target, velocity: 0 }
      apply()
      if (!open) setPresent(false)
    }
    const tick = (time: number) => {
      const done = advanceNotificationCountSpring(
        spring.current,
        target,
        lastTime ? time - lastTime : 16.667
      )
      lastTime = time
      apply()
      if (done) finish()
      else frame = requestAnimationFrame(tick)
    }
    if (reducedMotion || (spring.current.position === target && spring.current.velocity === 0))
      finish()
    else {
      apply()
      frame = requestAnimationFrame(tick)
    }
    return () => {
      cancelAnimationFrame(frame)
      observer?.disconnect()
    }
  }, [open, reducedMotion])

  return (
    <span
      ref={outer}
      aria-hidden="true"
      className="relative flex shrink-0 items-center justify-center overflow-visible"
      inert={!open}
    >
      <span ref={inner} className="w-max shrink-0 whitespace-nowrap tabular-nums text-subtle">
        {open || present ? count : null}
      </span>
    </span>
  )
}

export function NotificationGroupHeader({
  label,
  count,
  collapsed,
  onToggle,
}: {
  label: string
  count: number
  collapsed: boolean
  onToggle: () => void
}) {
  const countId = useId()
  return (
    <>
      <button
        type="button"
        aria-label={label}
        aria-describedby={countId}
        aria-expanded={!collapsed}
        onClick={onToggle}
        className="flex h-7 w-full items-center rounded-lg bg-surface-soft px-2.5 text-left text-xs text-muted-foreground outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-border-strong"
      >
        <span className="flex items-center gap-[5px]">
          <span>{label}</span>
          <NotificationGroupCount count={count} open={collapsed} />
          <span className="-ml-[5px] flex items-center">
            <svg
              viewBox="0 0 16 16"
              className="size-4 text-subtle transition-[opacity,transform] duration-100 ease-[ease] motion-reduce:transition-none"
              style={{ transform: collapsed ? 'rotate(0deg)' : 'rotate(90deg)' }}
              fill="currentColor"
              aria-hidden="true"
            >
              <path d="M7.00194 10.6239C6.66861 10.8183 6.25 10.5779 6.25 10.192V5.80802C6.25 5.42212 6.66861 5.18169 7.00194 5.37613L10.7596 7.56811C11.0904 7.76105 11.0904 8.23895 10.7596 8.43189L7.00194 10.6239Z" />
            </svg>
          </span>
        </span>
      </button>
      <span id={countId} className="sr-only">
        {count} notifications
      </span>
    </>
  )
}
