import { useVerticalScrollFade } from '@/hooks/useVerticalScrollFade'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { motion, useReducedMotion } from 'framer-motion'
import { useCallback, useId, useLayoutEffect, useRef } from 'react'
import { useCoordinatedDisclosure } from './ChatScrollLayoutContext'
import {
  COMMENTARY_DISCLOSURE_EASE,
  CommentaryDisclosure,
} from './CommentaryDisclosure'
import type { RunTimelineItem } from './types'

type ThinkingItem = Extract<RunTimelineItem, { kind: 'thinking' }>

const SCROLL_BOTTOM_EPSILON_PX = 8
const USER_SCROLL_INTENT_WINDOW_MS = 900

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

/**
 * Raw model reasoning window as a timeline row — a peer of tool rows.
 * Streaming windows are open by default with a live shimmer header; a sealed
 * window keeps its authored heading, with elapsed-time wording as a fallback.
 */
export const ThinkingTimelineRow = ({
  item,
  runActive = false,
}: {
  item: ThinkingItem
  runActive?: boolean
}) => {
  const panelId = useId()
  const shouldReduceMotion = useReducedMotion()
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const followLatestRef = useRef(true)
  const lastUserScrollIntentRef = useRef(0)
  const completed = item.completedAtMs !== null
  // A tool can become the foreground timeline item while the same reasoning
  // window remains open. Its disclosure follows the window/run lifecycle,
  // not which sibling currently owns the activity highlight.
  const live = !completed && runActive
  // Only promote a complete, standalone leading heading. Inline emphasis and
  // incomplete streaming delimiters remain content until the heading is complete.
  const heading = /^\s*\*\*([^\r\n]+?)\*\*(?:[ \t]*\r?\n|[ \t]*$)/.exec(item.text)
  const title = heading?.[1].trim()
  const reasoningText = title ? item.text.slice(heading![0].length).trimStart() : item.text
  const hasText = Boolean(item.text.trim())
  const hasBody = Boolean(reasoningText.trim())
  const label = title || (completed ? thoughtLabel(item.durationMs) : 'Thinking')
  const disclosure = useCoordinatedDisclosure({
    autoExpanded: live,
    source: 'thinking-row',
    targetId: panelId,
    label,
    timelineKind: 'thinking',
  })
  const expanded = disclosure.expanded
  const verticalFade = useVerticalScrollFade(scrollContainerRef, expanded)

  // Auto-collapse when the window seals, unless the user pinned it open.
  useLayoutEffect(() => {
    if (completed) {
      disclosure.clearClosedUserOverride()
    }
  }, [completed, disclosure.clearClosedUserOverride])

  useLayoutEffect(() => {
    const container = scrollContainerRef.current
    if (
      reasoningText.length === 0 ||
      !live ||
      !expanded ||
      !container ||
      !followLatestRef.current
    ) {
      return
    }
    container.scrollTop = Math.max(0, container.scrollHeight - container.clientHeight)
    verticalFade.sync()
  }, [expanded, live, reasoningText, verticalFade.sync])

  const markUserScrollIntent = useCallback(() => {
    lastUserScrollIntentRef.current = Date.now()
  }, [])

  const handleScroll = useCallback(() => {
    const container = scrollContainerRef.current
    verticalFade.sync()
    if (
      !container ||
      Date.now() - lastUserScrollIntentRef.current >= USER_SCROLL_INTENT_WINDOW_MS
    ) {
      return
    }
    const distanceFromBottom = container.scrollHeight - container.clientHeight - container.scrollTop
    followLatestRef.current = distanceFromBottom <= SCROLL_BOTTOM_EPSILON_PX
  }, [verticalFade.sync])

  if (!hasText && !live) {
    return null
  }

  if (!hasBody) {
    return (
      <div
        className="vestry-type-normal py-0"
        data-thinking-timeline-row
        data-thinking-active={live ? 'true' : 'false'}
        data-work-status-text
      >
        {live ? (
          <Shimmer as="span" cadenced className="text-sm text-muted-foreground" textSwapOnChange={false}>
            {label}
          </Shimmer>
        ) : <span className="text-sm text-muted-foreground">{label}</span>}
      </div>
    )
  }

  return (
    <div className="py-0" data-thinking-timeline-row data-thinking-active={live ? 'true' : 'false'}>
      <button
        type="button"
        onClick={disclosure.toggle}
        aria-expanded={expanded}
        aria-controls={panelId}
        data-work-status-text
        className="vestry-type-normal group flex items-center gap-2 text-left focus-visible:outline-none cursor-pointer"
      >
        {live ? (
          <Shimmer as="span" cadenced className="text-sm text-muted-foreground" textSwapOnChange={false}>
            {label}
          </Shimmer>
        ) : !completed ? (
          <span className="text-sm text-muted-foreground">{label}</span>
        ) : (
          <span className="text-sm text-muted-foreground group-hover:text-strong transition-colors">
            {label}
          </span>
        )}
        <motion.span
          aria-hidden="true"
          animate={{ rotate: expanded ? 90 : 0 }}
          transition={
            shouldReduceMotion
              ? { duration: 0 }
              : { duration: 0.3, ease: [...COMMENTARY_DISCLOSURE_EASE] }
          }
          className="text-subtle opacity-0 group-hover:opacity-100 transition-opacity"
        >
          <ChevronRightIcon className="h-3 w-3" strokeWidth={1.5} />
        </motion.span>
      </button>
      <CommentaryDisclosure
        id={panelId}
        open={expanded}
        onAnimationComplete={disclosure.finishLayoutChange}
      >
        <div
          ref={scrollContainerRef}
          data-thinking-scroll-container
          onScroll={handleScroll}
          onWheel={markUserScrollIntent}
          onTouchMove={markUserScrollIntent}
          onPointerDown={markUserScrollIntent}
          data-scroll-fade-managed
          style={verticalFade.style}
          className="vertical-scroll-fade-mask max-h-56 overflow-y-auto vcw-activity-detail-rail"
        >
          <p className="vestry-type-normal whitespace-pre-wrap text-subtle" data-work-status-text>
            {reasoningText}
          </p>
        </div>
      </CommentaryDisclosure>
    </div>
  )
}
