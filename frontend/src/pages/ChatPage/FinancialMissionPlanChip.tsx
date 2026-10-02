import type { FinancialMission, FinancialMissionNode } from '@/features/missions'
import { cn } from '@/lib/utils'
import * as TooltipPrimitive from '@radix-ui/react-tooltip'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useEffect, useMemo, useState } from 'react'

type MissionPlanStepStatus = 'pending' | 'in_progress' | 'completed'

type MissionPlanStep = {
  key: string
  step: string
  status: MissionPlanStepStatus
}

type FinancialMissionPlanChipProps = {
  mission: FinancialMission | null
  tooltipPortalContainer?: HTMLElement | null
}

const DONUT_MOUNT_DELAY_MS = 150
const DONUT_TRANSITION_DURATION_MS = 120

const LIGHT_PILL_CLASS =
  'thinking-orbs-light-pill inline-flex h-8 items-center gap-1.5 rounded-full bg-(--pill-fill) pr-3 pl-1.5 font-inherit text-[11px] leading-[13px] text-(--pill-fg) shadow-(--pill-stroke)'

function projectNodeStatus(node: FinancialMissionNode): MissionPlanStepStatus {
  // This chip shows plan progress, not data freshness. A stale step has run;
  // its inputs merely moved on. Reading it as pending would walk the progress
  // ring backwards while the step counter stays put.
  if (node.effective_state === 'succeeded' || node.effective_state === 'stale') {
    return 'completed'
  }
  if (node.effective_state === 'running') return 'in_progress'
  return 'pending'
}

export function buildFinancialMissionPlan(mission: FinancialMission): MissionPlanStep[] {
  return mission.nodes
    .filter((node) => node.status !== 'cancelled')
    .map((node, sourceIndex) => ({ node, sourceIndex }))
    .sort(
      (left, right) =>
        left.node.position - right.node.position || left.sourceIndex - right.sourceIndex
    )
    .map(({ node }) => ({
      key: node.id,
      step: node.title,
      status: projectNodeStatus(node),
    }))
}

function ProgressDonut({ percent }: { percent: number }) {
  const prefersReducedMotion = useReducedMotion() ?? false
  const [mountAnimationReady, setMountAnimationReady] = useState(false)
  const boundedPercent = Number.isFinite(percent) ? Math.min(100, Math.max(0, percent)) : 0

  useEffect(() => {
    if (prefersReducedMotion) return
    const timeout = window.setTimeout(() => setMountAnimationReady(true), DONUT_MOUNT_DELAY_MS)
    return () => window.clearTimeout(timeout)
  }, [prefersReducedMotion])

  const displayedPercent = prefersReducedMotion || mountAnimationReady ? boundedPercent : 0

  return (
    <svg
      aria-hidden="true"
      width="16"
      height="16"
      viewBox="0 0 16 16"
      className="shrink-0 text-blue-500"
      data-financial-mission-progress={boundedPercent}
    >
      <circle
        cx="8"
        cy="8"
        r="6"
        stroke="currentColor"
        strokeWidth="2"
        fill="none"
        opacity="0.16"
      />
      <circle
        cx="8"
        cy="8"
        r="6"
        stroke="currentColor"
        strokeWidth="2"
        opacity={boundedPercent === 0 ? 0 : 1}
        strokeLinecap="round"
        fill="none"
        pathLength="100"
        strokeDasharray="100"
        strokeDashoffset={100 - displayedPercent}
        transform="rotate(-90 8 8)"
        style={{
          transition: prefersReducedMotion
            ? 'none'
            : `stroke-dashoffset ${DONUT_TRANSITION_DURATION_MS}ms ease-out, opacity ${DONUT_TRANSITION_DURATION_MS}ms ease-out`,
        }}
      />
    </svg>
  )
}

function PendingStatusIcon() {
  return (
    <svg
      aria-hidden="true"
      width="16"
      height="16"
      viewBox="0 0 20 21"
      fill="none"
      className="block shrink-0"
    >
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M10 2.9032C14.3713 2.9032 17.915 6.4469 17.915 10.8182C17.915 15.1896 14.3713 18.7333 10 18.7333C5.62867 18.7333 2.08496 15.1896 2.08496 10.8182C2.08496 6.4469 5.62867 2.9032 10 2.9032ZM10 4.23328C6.3632 4.23328 3.41504 7.18144 3.41504 10.8182C3.41504 14.455 6.3632 17.4032 10 17.4032C13.6368 17.4032 16.585 14.455 16.585 10.8182C16.585 7.18144 13.6368 4.23328 10 4.23328Z"
        fill="currentColor"
      />
    </svg>
  )
}

function RunningStatusIcon() {
  const prefersReducedMotion = useReducedMotion() ?? false
  const [animationDelay] = useState(() => `-${Date.now() % 1_000}ms`)

  return (
    <span
      className={cn(
        'inline-flex h-fit w-fit items-center justify-center leading-none [contain:layout_paint_style]',
        !prefersReducedMotion && 'animate-spin'
      )}
      style={{ animationDelay }}
    >
      <svg
        aria-hidden="true"
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        className="shrink-0"
      >
        <path
          opacity="0.3"
          d="M18 12C18 8.68629 15.3137 6 12 6C8.68629 6 6 8.68629 6 12C6 15.3137 8.68629 18 12 18C15.3137 18 18 15.3137 18 12ZM20 12C20 16.4183 16.4183 20 12 20C7.58172 20 4 16.4183 4 12C4 7.58172 7.58172 4 12 4C16.4183 4 20 7.58172 20 12Z"
          fill="currentColor"
        />
        <path
          d="M12 4C16.4183 4 20 7.58172 20 12C20 16.4183 16.4183 20 12 20C7.58172 20 4 16.4183 4 12H6C6 15.3137 8.68629 18 12 18C15.3137 18 18 15.3137 18 12C18 8.68629 15.3137 6 12 6V4Z"
          fill="currentColor"
        />
      </svg>
    </span>
  )
}

function CompletedStatusIcon() {
  return (
    <svg
      aria-hidden="true"
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      className="block shrink-0 text-[color:var(--vestry-text-muted)]"
    >
      <circle cx="8" cy="8" r="7" fill="currentColor" />
      <path
        d="M5.2 8.15L7.05 10L10.85 5.9"
        stroke="white"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function PlanStatusIcon({ status }: { status: MissionPlanStepStatus }) {
  return (
    <span className="flex size-4 shrink-0 items-center justify-center overflow-hidden [&_svg]:size-4">
      {status === 'completed' ? (
        <CompletedStatusIcon />
      ) : status === 'in_progress' ? (
        <RunningStatusIcon />
      ) : (
        <PendingStatusIcon />
      )}
    </span>
  )
}

function PlanTooltipContent({ plan }: { plan: MissionPlanStep[] }) {
  return (
    <div className="flex max-h-[min(var(--radix-tooltip-content-available-height),calc(100vh-16px))] min-h-0 max-w-80 flex-1 flex-col overflow-hidden rounded-xl">
      <div className="vertical-scroll-fade-mask flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto px-2 py-2 [--edge-fade-distance:1rem]">
        {plan.map((item) => (
          <div
            key={item.key}
            data-financial-mission-step-status={item.status}
            className="flex max-w-80 min-w-0 items-start gap-2 text-[length:var(--vestry-type-detail-size)] leading-4"
          >
            <span className="inline-flex h-[1lh] w-4 shrink-0 items-center justify-center">
              <PlanStatusIcon status={item.status} />
            </span>
            <span
              className={cn(
                'max-w-72 min-w-0 break-words',
                item.status === 'completed'
                  ? 'text-[color:var(--vestry-text-subtle)]'
                  : 'text-[color:var(--vestry-text-muted)]'
              )}
            >
              {item.step}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

export function FinancialMissionPlanChip({
  mission,
  tooltipPortalContainer,
}: FinancialMissionPlanChipProps) {
  const prefersReducedMotion = useReducedMotion() ?? false
  const plan = useMemo(() => (mission ? buildFinancialMissionPlan(mission) : []), [mission])

  // Mirrors AgentActivityPill so the two pills share one enter/exit motion.
  return (
    <AnimatePresence mode="wait">
      {mission !== null && plan.length > 0 ? (
        <motion.div
          key={mission.id}
          initial={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.98 }}
          animate={{ opacity: 1, scale: 1 }}
          exit={prefersReducedMotion ? { opacity: 0, scale: 1 } : { opacity: 0, scale: 0.98 }}
          transition={{ duration: prefersReducedMotion ? 0.12 : 0.2, ease: 'easeInOut' }}
        >
          <MissionPlanPill plan={plan} tooltipPortalContainer={tooltipPortalContainer} />
        </motion.div>
      ) : null}
    </AnimatePresence>
  )
}

function MissionPlanPill({
  plan,
  tooltipPortalContainer,
}: {
  plan: MissionPlanStep[]
  tooltipPortalContainer?: HTMLElement | null
}) {
  const [boardOpen, setBoardOpen] = useState(false)
  const [portalContainer, setPortalContainer] = useState<HTMLDivElement | null>(null)

  const inProgressIndex = plan.findIndex((item) => item.status === 'in_progress')
  const firstIncompleteIndex = plan.findIndex((item) => item.status !== 'completed')
  const currentIndex =
    inProgressIndex >= 0
      ? inProgressIndex
      : firstIncompleteIndex >= 0
        ? firstIncompleteIndex
        : plan.length - 1
  const completedCount = plan.reduce(
    (count, item) => count + Number(item.status === 'completed'),
    0
  )
  const percent = (completedCount / plan.length) * 100
  const progressLabel = `Step ${currentIndex + 1} / ${plan.length}`

  return (
    <div ref={setPortalContainer} data-financial-mission-plan-chip className="relative">
      <TooltipPrimitive.Provider delayDuration={0} skipDelayDuration={0}>
        <TooltipPrimitive.Root
          open={boardOpen}
          onOpenChange={setBoardOpen}
          delayDuration={0}
          disableHoverableContent={false}
        >
          <TooltipPrimitive.Trigger asChild>
            <button
              type="button"
              aria-expanded={boardOpen}
              onClick={() => setBoardOpen(true)}
              onFocus={() => setBoardOpen(true)}
              className={cn(
                LIGHT_PILL_CLASS,
                'cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-ring/50'
              )}
            >
              <ProgressDonut percent={percent} />
              <span className="whitespace-nowrap tabular-nums">{progressLabel}</span>
            </button>
          </TooltipPrimitive.Trigger>
          <TooltipPrimitive.Portal
            container={tooltipPortalContainer ?? portalContainer ?? undefined}
          >
            <TooltipPrimitive.Content
              side="top"
              align="center"
              sideOffset={8}
              collisionPadding={8}
              className="pointer-events-auto z-[100] m-px flex w-fit select-none flex-col whitespace-normal break-words rounded-xl bg-popover/90 font-sans text-popover-foreground shadow-xl ring-[0.5px] ring-border backdrop-blur-sm outline-none"
              style={{
                maxWidth:
                  'min(24rem, var(--radix-tooltip-content-available-width), calc(100vw - 16px))',
                maxHeight: 'min(var(--radix-tooltip-content-available-height), calc(100vh - 16px))',
              }}
            >
              <PlanTooltipContent plan={plan} />
            </TooltipPrimitive.Content>
          </TooltipPrimitive.Portal>
        </TooltipPrimitive.Root>
      </TooltipPrimitive.Provider>
    </div>
  )
}
