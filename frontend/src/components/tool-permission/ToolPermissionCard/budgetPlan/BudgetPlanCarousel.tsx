import { createPortal } from 'react-dom'
import { type PanInfo, animate, motion, useMotionValue } from 'framer-motion'
import { startTransition, useCallback, useEffect, useRef, useState } from 'react'

import {
  APP_SIDEBAR_RESIZE_END_EVENT,
  isAppSidebarResizing,
} from '@/components/layout/appSidebarResizeLifecycle'
import { cn } from '@/lib/utils'
import type { ProposalItemView } from '../../proposals/types'
import type { BudgetAllocationPaletteName } from './BudgetAllocationSankey'
import {
  type BudgetPlanScope,
  budgetPlanScenarioTitle,
  BudgetPlanDecision,
  renderBudgetPlanScenarioCard,
} from './index'

type BudgetPlanCarouselProps = {
  decisionContainer?: HTMLElement | null
  items: ProposalItemView[]
  approveScenario: (item: ProposalItemView, scope: Exclude<BudgetPlanScope, ''>) => Promise<void>
  rejectScenario: (item: ProposalItemView) => Promise<void>
  pendingItemId: string | null
  pendingItemAction: 'approve' | 'reject' | null
  canApproveItem: boolean
  canRejectItem: boolean
  categoryLabelById: ReadonlyMap<string, string>
  allocationPalette?: BudgetAllocationPaletteName
}

const CARD_SPACING = 16
const MAX_VISIBLE_BEHIND = 2
const SCALE_STEP = 0.04
const DRAG_THRESHOLD = 50
const SCROLL_THRESHOLD = 12
const SCROLL_COOLDOWN_MS = 260
const STACK_TRANSITION = { type: 'spring', stiffness: 260, damping: 30 } as const
const DRAG_RESET_TRANSITION = { type: 'spring', stiffness: 300, damping: 30 } as const
const TOP_HEADROOM = CARD_SPACING * MAX_VISIBLE_BEHIND

type CardMotionTarget = {
  x: number
  y: number
  scale: number
  opacity: number
  zIndex: number
  rotateX: number
  rotateZ: number
}

const StandaloneScenarioCard = ({ children }: { children: React.ReactNode }) => (
  <div className="rounded-2xl border border-zinc-200/70 bg-white px-5 py-5 shadow-[0_1px_2px_rgba(0,0,0,0.03),0_12px_28px_-12px_rgba(0,0,0,0.12)]">
    {children}
  </div>
)

/** Reports its rendered height so the stage can size to the active card. */
const MeasuredCard = ({
  onHeight,
  children,
}: {
  onHeight: (height: number) => void
  children: React.ReactNode
}) => {
  const ref = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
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
      onHeight(el.offsetHeight)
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
  }, [onHeight])
  return (
    <div ref={ref}>
      <StandaloneScenarioCard>{children}</StandaloneScenarioCard>
    </div>
  )
}

export const BudgetPlanCarousel = ({
  items,
  decisionContainer,
  approveScenario,
  rejectScenario,
  pendingItemId,
  pendingItemAction,
  canApproveItem,
  canRejectItem,
  categoryLabelById,
  allocationPalette,
}: BudgetPlanCarouselProps) => {
  const [activeIndex, setActiveIndex] = useState(0)
  const [heights, setHeights] = useState<Record<string, number>>({})
  const [isDragging, setIsDragging] = useState(false)
  const stageRef = useRef<HTMLDivElement | null>(null)
  const scrollLockedRef = useRef(false)
  const scrollCooldownRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const dragging = useRef(false)
  const dragX = useMotionValue(0)

  const total = items.length
  const safeActive = ((activeIndex % total) + total) % total

  const goTo = useCallback(
    (next: number) => {
      const normalizedNext = ((next % total) + total) % total
      if (normalizedNext === safeActive) return

      startTransition(() => {
        setActiveIndex(normalizedNext)
      })
    },
    [safeActive, total]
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
    if (!stage) return

    const handleWheel = (event: WheelEvent) => {
      event.preventDefault()
      event.stopPropagation()

      if (scrollLockedRef.current) return

      const delta = Math.abs(event.deltaY) >= Math.abs(event.deltaX) ? event.deltaY : event.deltaX
      if (Math.abs(delta) < SCROLL_THRESHOLD) return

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
  }, [goTo, safeActive])

  const reportHeight = useCallback((itemId: string, height: number) => {
    setHeights((current) =>
      current[itemId] === height ? current : { ...current, [itemId]: height }
    )
  }, [])

  const handleDragEnd = useCallback(
    (_e: unknown, info: PanInfo) => {
      dragging.current = false
      setIsDragging(false)

      if (info.offset.x > DRAG_THRESHOLD) {
        goTo(safeActive + 1)
      } else if (info.offset.x < -DRAG_THRESHOLD) {
        goTo(safeActive - 1)
      }
      animate(dragX, 0, DRAG_RESET_TRANSITION)
    },
    [goTo, safeActive, dragX]
  )

  const handleCardClick = useCallback(
    (index: number) => {
      if (index !== safeActive && !isDragging) {
        goTo(index)
      }
    },
    [goTo, isDragging, safeActive]
  )

  const getCardStyle = useCallback(
    (index: number): CardMotionTarget => {
      const offset = (((index - safeActive) % total) + total) % total
      const depth = Math.min(offset, MAX_VISIBLE_BEHIND)
      const hidden = offset > MAX_VISIBLE_BEHIND
      return {
        x: 0,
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

  const renderScenario = (item: ProposalItemView) =>
    renderBudgetPlanScenarioCard(item, categoryLabelById, allocationPalette)

  const renderScenarioActions = (item: ProposalItemView) =>
    decisionContainer
      ? createPortal(
          <BudgetPlanDecision
            key={item.item_id}
            item={item}
            approveScenario={approveScenario}
            rejectScenario={rejectScenario}
            pendingItemId={pendingItemId}
            pendingItemAction={pendingItemAction}
            canApproveItem={canApproveItem}
            canRejectItem={canRejectItem}
          />,
          decisionContainer
        )
      : null

  // Single scenario: no carousel chrome.
  if (total <= 1) {
    const item = items[0]
    return (
      <div className="w-full">
        <StandaloneScenarioCard>{renderScenario(item)}</StandaloneScenarioCard>
        {renderScenarioActions(item)}
      </div>
    )
  }

  const activeId = items[safeActive].item_id
  const activeHeight = heights[activeId] ?? 0
  const stageHeight = activeHeight > 0 ? activeHeight + TOP_HEADROOM : undefined

  return (
    <div className="flex w-full flex-col">
      <div
        ref={stageRef}
        className="relative"
        style={{ height: stageHeight, perspective: 1500, transition: 'height 300ms ease-out' }}
      >
        {items.map((item, index) => {
          const target = getCardStyle(index)
          const isActive = index === safeActive
          const offset = (((index - safeActive) % total) + total) % total
          const hidden = offset > MAX_VISIBLE_BEHIND

          return (
            <motion.div
              key={item.item_id}
              className="absolute inset-x-0 top-0"
              style={{
                zIndex: target.zIndex,
                transformOrigin: 'top center',
                x: isActive ? dragX : 0,
                pointerEvents: hidden ? 'none' : 'auto',
                cursor: isActive ? 'grab' : 'pointer',
                userSelect: 'none',
                transformStyle: 'preserve-3d',
              }}
              animate={target}
              transition={STACK_TRANSITION}
              drag={isActive ? 'x' : false}
              dragConstraints={{ left: 0, right: 0 }}
              dragElastic={0.2}
              whileDrag={{ cursor: 'grabbing' }}
              onDragStart={() => {
                dragging.current = true
                setIsDragging(true)
              }}
              onDragEnd={handleDragEnd}
              onClick={() => {
                handleCardClick(index)
              }}
              aria-hidden={!isActive}
            >
              <MeasuredCard onHeight={(height) => reportHeight(item.item_id, height)}>
                {renderScenario(item)}
              </MeasuredCard>
            </motion.div>
          )
        })}
        <div
          className="absolute top-1/2 -right-16 z-[200] flex -translate-y-1/2 flex-col items-center gap-1.5"
          role="tablist"
          aria-label="Budget plan scenarios"
        >
          {items.map((item, index) => {
            const active = index === safeActive
            return (
              <button
                key={item.item_id}
                type="button"
                role="tab"
                aria-selected={active}
                aria-label={budgetPlanScenarioTitle(item)}
                className={cn(
                  'w-1.5 rounded-full transition-all duration-300',
                  active ? 'h-5 bg-zinc-900' : 'h-1.5 bg-zinc-300 hover:bg-zinc-400'
                )}
                onClick={() => goTo(index)}
              />
            )
          })}
        </div>
      </div>
      {renderScenarioActions(items[safeActive])}
    </div>
  )
}
