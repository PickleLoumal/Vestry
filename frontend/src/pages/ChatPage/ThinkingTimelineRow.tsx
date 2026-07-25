import { Shimmer } from '@/components/ai-elements/shimmer'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useCallback, useId, useLayoutEffect, useRef, useState } from 'react'
import type { RunTimelineItem } from './types'

type ThinkingItem = Extract<RunTimelineItem, { kind: 'thinking' }>

const PANEL_MAX_HEIGHT_PX = 320
const COLLAPSE_TRANSITION_SEC = 0.18
const SCROLL_BOTTOM_EPSILON_PX = 8
const USER_SCROLL_INTENT_WINDOW_MS = 900
const EASE = [0.23, 1, 0.32, 1] as const

const thoughtLabel = (durationMs: number | null | undefined): string => {
  if (typeof durationMs !== 'number' || !Number.isFinite(durationMs) || durationMs <= 0) {
    return 'Thought for a moment'
  }
  const seconds = Math.max(1, Math.round(durationMs / 1000))
  if (seconds < 60) {
    return `Thought for ${seconds}s`
  }
  const minutes = Math.floor(seconds / 60)
  return `Thought for ${minutes}m ${seconds % 60}s`
}

const completedLabel = (item: ThinkingItem): string => {
  const duration = thoughtLabel(item.durationMs)
  if (item.status === 'truncated') return `${duration} · truncated`
  if (item.status === 'error') return `${duration} · interrupted`
  if (item.status === 'cancelled') return `${duration} · cancelled`
  return duration
}

/**
 * Raw model reasoning window as a timeline row — a peer of tool rows.
 * Streaming windows are open by default with a live shimmer header; a sealed
 * window collapses to "Thought for Xs" unless the user expanded it.
 */
export const ThinkingTimelineRow = ({
  item,
  isActive = false,
}: {
  item: ThinkingItem
  isActive?: boolean
}) => {
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null)
  const panelId = useId()
  const shouldReduceMotion = useReducedMotion()
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const followLatestRef = useRef(true)
  const lastUserScrollIntentRef = useRef(0)
  const streaming = item.status === 'streaming'
  const live = streaming && isActive
  const hasText = Boolean(item.text.trim())
  const expanded = userExpanded ?? live

  // Auto-collapse when the window seals, unless the user pinned it open.
  useLayoutEffect(() => {
    if (!streaming) {
      setUserExpanded((current) => (current === true ? current : null))
    }
  }, [streaming])

  useLayoutEffect(() => {
    const container = scrollContainerRef.current
    if (!live || !expanded || !container || !followLatestRef.current) {
      return
    }
    container.scrollTop = Math.max(0, container.scrollHeight - container.clientHeight)
  }, [expanded, item.text, live])

  const markUserScrollIntent = useCallback(() => {
    lastUserScrollIntentRef.current = Date.now()
  }, [])

  const handleScroll = useCallback(() => {
    const container = scrollContainerRef.current
    if (
      !container ||
      Date.now() - lastUserScrollIntentRef.current >= USER_SCROLL_INTENT_WINDOW_MS
    ) {
      return
    }
    const distanceFromBottom = container.scrollHeight - container.clientHeight - container.scrollTop
    followLatestRef.current = distanceFromBottom <= SCROLL_BOTTOM_EPSILON_PX
  }, [])

  if (!hasText && !live) {
    return null
  }

  if (!hasText) {
    return (
      <div
        className="vestry-type-normal py-0"
        data-thinking-timeline-row
        data-thinking-status={item.status}
        data-work-status-text
      >
        <Shimmer as="span" className="text-sm text-zinc-500" textSwapOnChange={false}>
          Thinking
        </Shimmer>
      </div>
    )
  }

  return (
    <div className="py-0" data-thinking-timeline-row data-thinking-status={item.status}>
      <button
        type="button"
        onClick={() => setUserExpanded((current) => !(current ?? live))}
        aria-expanded={expanded}
        aria-controls={panelId}
        data-work-status-text
        className="vestry-type-normal group flex items-center gap-2 text-left focus-visible:outline-none cursor-pointer"
      >
        {live ? (
          <Shimmer as="span" className="text-sm text-zinc-500">
            Thinking
          </Shimmer>
        ) : streaming ? (
          <span className="text-sm text-zinc-500">Thinking</span>
        ) : (
          <span className="text-sm text-zinc-500 group-hover:text-zinc-700 transition-colors">
            {completedLabel(item)}
          </span>
        )}
        <motion.span
          aria-hidden="true"
          animate={{ rotate: expanded ? 90 : 0 }}
          transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.15 }}
          className="text-zinc-400 opacity-0 group-hover:opacity-100 transition-opacity"
        >
          <ChevronRightIcon className="h-3 w-3" strokeWidth={1.5} />
        </motion.span>
      </button>
      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div
            id={panelId}
            initial={shouldReduceMotion ? false : { opacity: 0, maxHeight: 0 }}
            animate={{ opacity: 1, maxHeight: PANEL_MAX_HEIGHT_PX }}
            exit={shouldReduceMotion ? { opacity: 0 } : { opacity: 0, maxHeight: 0 }}
            transition={
              shouldReduceMotion
                ? { duration: 0 }
                : { duration: COLLAPSE_TRANSITION_SEC, ease: [...EASE] }
            }
            className="overflow-hidden"
          >
            <div
              ref={scrollContainerRef}
              data-thinking-scroll-container
              onScroll={handleScroll}
              onWheel={markUserScrollIntent}
              onTouchMove={markUserScrollIntent}
              onPointerDown={markUserScrollIntent}
              className="mt-2 max-h-72 overflow-y-auto border-l border-zinc-200 pl-3"
            >
              <p
                className="vestry-type-normal whitespace-pre-wrap text-zinc-400"
                data-work-status-text
              >
                {item.text}
              </p>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
