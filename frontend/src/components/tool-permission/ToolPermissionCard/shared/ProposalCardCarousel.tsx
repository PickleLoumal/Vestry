import { type PanInfo, motion, useReducedMotion } from 'framer-motion'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

import {
  APP_SIDEBAR_RESIZE_END_EVENT,
  isAppSidebarResizing,
} from '@/components/layout/appSidebarResizeLifecycle'
import { cn } from '@/lib/utils'

type ProposalCardCarouselProps<Item> = {
  items: Item[]
  ariaLabel: string
  itemLabel: (item: Item) => string
  renderItem: (item: Item) => React.ReactNode
  renderActions?: (item: Item) => React.ReactNode
  cardClassName?: string
  navigationDisabled?: boolean
  expandOnHover?: boolean
}

const CARD_SPACING = 16
const MAX_VISIBLE_BEHIND = 2
const SCALE_STEP = 0.04
const DRAG_THRESHOLD = 50
const SCROLL_THRESHOLD = 12
const SCROLL_COOLDOWN_MS = 260
const STACK_TRANSITION = { type: 'spring', stiffness: 260, damping: 30 } as const
const TOP_HEADROOM = CARD_SPACING * MAX_VISIBLE_BEHIND

type CardMotionTarget = {
  y: number
  scale: number
  opacity: number
  zIndex: number
  rotateX: number
  rotateZ: number
}

const StandaloneProposalCard = ({
  children,
  className,
}: {
  children: React.ReactNode
  className?: string
}) => (
  <div
    className={cn(
      'rounded-2xl border border-border/70 bg-background px-5 py-5 shadow-[0_1px_2px_rgba(0,0,0,calc(0.03*var(--shadow-strength))),0_12px_28px_-12px_rgba(0,0,0,calc(0.12*var(--shadow-strength)))]',
      className
    )}
  >
    {children}
  </div>
)

/** Reports its rendered height so the stage can size to the active card. */
const MeasuredCard = ({
  itemId,
  onHeight,
  children,
  className,
  inactive,
}: {
  itemId: string
  onHeight: (itemId: string, height: number) => void
  children: React.ReactNode
  className?: string
  inactive: boolean
}) => {
  const ref = useRef<HTMLDivElement | null>(null)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    let measurementPending = false
    // offsetHeight is the element's own layout height and ignores ancestor `scale`
    // transforms — getBoundingClientRect would report the shrunk height of cards that
    // are currently scaled down behind the stack, undersizing the stage.
    const report = () => {
      if (isAppSidebarResizing()) {
        measurementPending = true
        return
      }
      measurementPending = false
      onHeight(itemId, el.offsetHeight)
    }
    const reportAfterSidebarResize = () => {
      if (measurementPending) report()
    }
    report()
    const ro = new ResizeObserver(report)
    ro.observe(el)
    window.addEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reportAfterSidebarResize)
    return () => {
      ro.disconnect()
      window.removeEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reportAfterSidebarResize)
    }
  }, [itemId, onHeight])
  return (
    <div ref={ref} inert={inactive}>
      <StandaloneProposalCard className={className}>{children}</StandaloneProposalCard>
    </div>
  )
}

export const ProposalCardCarousel = <Item extends { item_id: string }>({
  items,
  ariaLabel,
  itemLabel,
  renderItem,
  renderActions,
  cardClassName,
  navigationDisabled = false,
  expandOnHover = false,
}: ProposalCardCarouselProps<Item>) => {
  const [activeIndex, setActiveIndex] = useState(0)
  const [heights, setHeights] = useState<Record<string, number>>({})
  const draggingRef = useRef(false)
  const suppressClickRef = useRef(false)
  const [hovered, setHovered] = useState(false)
  const [focused, setFocused] = useState(false)
  const [touchExpanded, setTouchExpanded] = useState(false)
  const prefersReducedMotion = useReducedMotion()
  const stageRef = useRef<HTMLDivElement | null>(null)
  const scrollLockedRef = useRef(false)
  const scrollCooldownRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const total = items.length
  const safeActive = total > 0 ? ((activeIndex % total) + total) % total : 0
  const expanded = expandOnHover && (hovered || focused || touchExpanded)

  const goTo = useCallback(
    (next: number) => {
      if (navigationDisabled || total <= 1) return
      const normalizedNext = ((next % total) + total) % total
      if (normalizedNext === safeActive) return

      setActiveIndex(normalizedNext)
    },
    [navigationDisabled, safeActive, total]
  )

  useEffect(
    () => () => {
      if (scrollCooldownRef.current) {
        clearTimeout(scrollCooldownRef.current)
      }
    },
    []
  )

  useEffect(() => {
    const stage = stageRef.current
    if (!stage || total <= 1 || navigationDisabled || expandOnHover) return

    const handleWheel = (event: WheelEvent) => {
      if (draggingRef.current) return

      const delta = Math.abs(event.deltaY) >= Math.abs(event.deltaX) ? event.deltaY : event.deltaX
      if (Math.abs(delta) < SCROLL_THRESHOLD) return
      event.preventDefault()
      event.stopPropagation()
      if (scrollLockedRef.current) return

      scrollLockedRef.current = true
      goTo(delta > 0 ? safeActive + 1 : safeActive - 1)

      scrollCooldownRef.current = setTimeout(() => {
        scrollLockedRef.current = false
        scrollCooldownRef.current = null
      }, SCROLL_COOLDOWN_MS)
    }

    stage.addEventListener('wheel', handleWheel, { passive: false })
    return () => {
      stage.removeEventListener('wheel', handleWheel)
    }
  }, [goTo, safeActive, total, navigationDisabled, expandOnHover])

  const reportHeight = useCallback((itemId: string, height: number) => {
    setHeights((current) =>
      current[itemId] === height ? current : { ...current, [itemId]: height }
    )
  }, [])

  const handleDragEnd = useCallback(
    (_e: unknown, info: PanInfo) => {
      draggingRef.current = false
      suppressClickRef.current = true

      if (info.offset.x > DRAG_THRESHOLD) {
        goTo(safeActive + 1)
      } else if (info.offset.x < -DRAG_THRESHOLD) {
        goTo(safeActive - 1)
      }
    },
    [goTo, safeActive]
  )

  const handleCardClick = useCallback(
    (index: number) => {
      if (suppressClickRef.current) {
        suppressClickRef.current = false
        return
      }
      if (!expandOnHover && index !== safeActive && !draggingRef.current) {
        goTo(index)
      }
    },
    [goTo, safeActive, expandOnHover]
  )

  const getCardStyle = useCallback(
    (index: number): CardMotionTarget => {
      const offset = (((index - safeActive) % total) + total) % total
      const depth = Math.min(offset, MAX_VISIBLE_BEHIND)
      const hidden = offset > MAX_VISIBLE_BEHIND
      return {
        y: TOP_HEADROOM - depth * CARD_SPACING,
        scale: 1 - depth * SCALE_STEP,
        opacity: hidden ? 0 : 1,
        zIndex: total - offset,
        rotateX: 0,
        rotateZ: 0,
      }
    },
    [safeActive, total]
  )

  if (total === 0) return null

  // A single card has no carousel chrome.
  if (total <= 1) {
    const item = items[0]
    return (
      <div className="w-full">
        <StandaloneProposalCard className={cardClassName}>
          {renderItem(item)}
        </StandaloneProposalCard>
        {renderActions?.(item)}
      </div>
    )
  }

  const activeId = items[safeActive].item_id
  const activeHeight = heights[activeId] ?? 0
  const allMeasured = items.every((item) => (heights[item.item_id] ?? 0) > 0)
  const offsets: number[] = []
  let expandedHeight = 0
  for (const item of items) {
    offsets.push(expandedHeight)
    expandedHeight += (heights[item.item_id] ?? activeHeight) + CARD_SPACING
  }
  expandedHeight -= CARD_SPACING
  const stageHeight =
    activeHeight > 0 ? (expanded ? expandedHeight : activeHeight + TOP_HEADROOM) : undefined
  const transition = prefersReducedMotion ? { duration: 0 } : STACK_TRANSITION

  return (
    <div
      className="flex w-full flex-col"
      data-proposal-stack={expandOnHover ? 'expand' : 'carousel'}
    >
      <motion.div
        ref={stageRef}
        className="relative isolate"
        initial={false}
        animate={{ height: stageHeight }}
        transition={transition}
        style={{ perspective: 1500 }}
        // Flow layout on the first paint avoids an empty stage before measurement.
        data-expanded={expanded}
        onPointerEnter={(event) => {
          if (event.pointerType !== 'touch') setHovered(true)
        }}
        onPointerLeave={() => setHovered(false)}
        onFocusCapture={() => setFocused(true)}
        onBlurCapture={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setFocused(false)
        }}
        onPointerDownCapture={(event) => {
          suppressClickRef.current = false
          if (expandOnHover && event.pointerType === 'touch') setTouchExpanded(true)
        }}
      >
        {items.map((item, index) => {
          const target = expanded
            ? {
                y: offsets[index],
                scale: 1,
                opacity: 1,
                zIndex: total - index,
                rotateX: 0,
                rotateZ: 0,
              }
            : getCardStyle(index)
          const isActive = index === safeActive
          const { zIndex, ...motionTarget } = target
          const offset = (((index - safeActive) % total) + total) % total
          const hidden = !expanded && offset > MAX_VISIBLE_BEHIND

          return (
            <motion.div
              key={item.item_id}
              data-proposal-item={item.item_id}
              className={cn('inset-x-0 top-0', allMeasured || index > 0 ? 'absolute' : 'relative')}
              initial={false}
              style={{
                zIndex,
                transformOrigin: 'top center',
                pointerEvents: hidden ? 'none' : 'auto',
                cursor:
                  expandOnHover || navigationDisabled ? 'auto' : isActive ? 'grab' : 'pointer',
                userSelect: expandOnHover ? 'auto' : 'none',
                transformStyle: 'preserve-3d',
                overflow: !expanded && !isActive ? 'hidden' : 'visible',
              }}
              animate={{
                ...motionTarget,
                // Collapsed cards share the front height so taller rear cards
                // cannot protrude into the next answer block.
                height:
                  activeHeight > 0
                    ? expanded
                      ? (heights[item.item_id] ?? activeHeight)
                      : activeHeight
                    : undefined,
              }}
              transition={transition}
              // Each card owns its drag offset. Sharing x with the next active
              // card made it inherit the released offset, then jump back to zero.
              drag={!expandOnHover && isActive && !navigationDisabled ? 'x' : false}
              dragSnapToOrigin
              dragMomentum={false}
              dragTransition={{ bounceStiffness: 300, bounceDamping: 30 }}
              dragConstraints={{ left: 0, right: 0 }}
              dragElastic={0.2}
              whileDrag={{ cursor: 'grabbing' }}
              onDragStart={() => {
                draggingRef.current = true
                suppressClickRef.current = false
              }}
              onDragEnd={handleDragEnd}
              onClick={() => {
                handleCardClick(index)
              }}
              aria-hidden={!expanded && !isActive}
            >
              <MeasuredCard
                itemId={item.item_id}
                className={cardClassName}
                inactive={!expanded && !isActive}
                onHeight={reportHeight}
              >
                {renderItem(item)}
              </MeasuredCard>
            </motion.div>
          )
        })}
        {!expandOnHover && (
          <div
            className="absolute top-1/2 -right-16 z-[200] flex -translate-y-1/2 flex-col items-center gap-1.5"
            role="tablist"
            aria-label={ariaLabel}
          >
            {items.map((item, index) => {
              const active = index === safeActive
              return (
                <button
                  key={item.item_id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  aria-label={itemLabel(item)}
                  disabled={navigationDisabled}
                  className={cn(
                    'w-1.5 rounded-full transition-all duration-300',
                    active ? 'h-5 bg-inverse' : 'h-1.5 bg-surface-strong hover:bg-zinc-400'
                  )}
                  onClick={() => goTo(index)}
                />
              )
            })}
          </div>
        )}
      </motion.div>
      {expandOnHover && touchExpanded && (
        <button
          type="button"
          className="mt-2 self-end text-xs text-muted-foreground"
          onClick={() => {
            setTouchExpanded(false)
            setFocused(false)
          }}
        >
          Collapse accounts
        </button>
      )}
      {renderActions?.(items[safeActive])}
    </div>
  )
}
