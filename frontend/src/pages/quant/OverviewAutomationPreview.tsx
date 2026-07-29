import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import { Skeleton } from '@/components/ui/skeleton'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { automationCreateAiPrefill } from '@/features/automations/AutomationCreateMenu'
import { getAutomationRunPreview, listAutomationRuns } from '@/features/automations/api'
import { automationExpertIdentity } from '@/features/automations/avatar'
import {
  automationKeys,
  useAutomationSkills,
  useAutomations,
  useMarkAutomationRunReviewed,
} from '@/features/automations/hooks'
import type {
  Automation,
  AutomationRun,
  AutomationRunPreview,
  AutomationSkill,
} from '@/features/automations/types'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import { UserCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueries } from '@tanstack/react-query'
import BoringAvatar from 'boring-avatars'
import { formatDistanceToNow } from 'date-fns'
import { GitBranch, Plus } from 'lucide-react'
import { type ReactNode, useMemo, useRef } from 'react'
import { Link, useNavigate } from 'react-router'
import { getCurrentBudgetMonthValue } from './overviewBudgetPeriod'

const OVERVIEW_CARD_EDGE_CLASS =
  'shadow-[0_0_0_1px_rgba(0,0,0,0.045),0_1px_2px_-1px_rgba(0,0,0,0.025)]'
const EXPERT_CARD_WIDTH_CLASS = 'w-[clamp(20rem,31%,24rem)]'
const BUDGET_RING_TICK_COUNT = 96
const BUDGET_RING_TICKS = Array.from({ length: BUDGET_RING_TICK_COUNT }, (_, tick) => tick)
const BUDGET_RING_EMPTY_FILL = 'rgba(228, 228, 231, 0.7)'
const BUDGET_RING_MARKER_FILL = '#f2b705'
const BUDGET_RING_CRITICAL_FILL = '#dc2626'

function budgetRingTickFill(filledIndex: number, filledCount: number): string {
  if (filledCount <= 0) return BUDGET_RING_EMPTY_FILL
  const position = filledIndex / Math.max(filledCount - 1, 1)
  if (position < 0.35) return '#5a9a88'
  if (position < 0.7) return '#6dad95'
  return '#77bba6'
}

function budgetRingTickColor({
  tick,
  filledTicks,
  paceMarkerTick,
  criticalRisk,
}: {
  tick: number
  filledTicks: number
  paceMarkerTick: number | null
  criticalRisk?: boolean
}): string {
  if (tick === paceMarkerTick) return BUDGET_RING_MARKER_FILL
  if (criticalRisk && paceMarkerTick != null && tick > paceMarkerTick && tick < filledTicks) {
    return BUDGET_RING_CRITICAL_FILL
  }
  return tick < filledTicks ? budgetRingTickFill(tick, filledTicks) : BUDGET_RING_EMPTY_FILL
}

function budgetRingAriaLabel({
  progress,
  filledTicks,
  paceMarker,
}: {
  progress: number | null
  filledTicks: number
  paceMarker: number | null
}): string {
  if (progress == null) return 'Monthly budget progress unavailable'
  const markerLabel =
    paceMarker == null ? '' : `, pace marker at ${(paceMarker * 100).toFixed(0)} percent`
  return `About ${(progress * 100).toFixed(0)} percent; ${filledTicks} filled circular segments${markerLabel}`
}

export type OverviewAutomationExpert = {
  automation: Automation
  run: AutomationRun | null
  preview: AutomationRunPreview | null
  isLoading?: boolean
  isPreviewLoading?: boolean
}

function latestRun(runs: AutomationRun[] | undefined): AutomationRun | null {
  if (!runs?.length) return null
  return (
    [...runs].sort((left, right) => {
      return new Date(right.updated_at).getTime() - new Date(left.updated_at).getTime()
    })[0] ?? null
  )
}

function formatRunTime(value: string | null | undefined) {
  if (!value) return 'Not run yet'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return formatDistanceToNow(date, { addSuffix: true })
}

function previewText(
  automation: Automation,
  run: AutomationRun | null,
  preview: AutomationRunPreview | null
) {
  if (preview?.summary) return preview.summary
  if (run?.status === 'running' || run?.status === 'queued') {
    return 'Vestry is reviewing the latest changes. Its verified summary will appear here when the run completes.'
  }
  if (run?.status === 'needs_approval') {
    return 'This expert needs one decision from you before the review can continue.'
  }
  if (run?.status === 'failed') {
    return run.error || 'The latest review did not complete. Open the automation to inspect it.'
  }
  return automation.instruction
}

function humanizeIdentifier(value: string) {
  return value
    .replace(/[-_]+/g, ' ')
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
    .trim()
}

function skillLabels(automation: Automation, skills: AutomationSkill[]) {
  const skillNames = new Map(skills.map((skill) => [skill.id, skill.display_name]))
  const configuredSkills = automation.execution_config.skill_ids
    .map((skillId) => skillNames.get(skillId) || humanizeIdentifier(skillId))
    .filter(Boolean)
    .slice(0, 3)
  if (configuredSkills.length) return configuredSkills

  const capabilities = automation.execution_config.enabled_tool_names
    .map(humanizeIdentifier)
    .slice(0, 3)
  if (capabilities.length) return capabilities
  return ['Financial review', 'Evidence', 'Follow-through']
}

function AutomationPersonaAvatar({
  automation,
  className,
}: {
  automation: Automation
  className?: string
}) {
  const { avatar } = automationExpertIdentity(automation)
  return (
    <Avatar
      className={cn(
        'size-10 rounded-full outline outline-1 -outline-offset-1 outline-black/10',
        className
      )}
    >
      <BoringAvatar
        size="100%"
        name={avatar.seed}
        variant={avatar.variant}
        colors={avatar.colors}
        className="size-full"
        aria-hidden
      />
    </Avatar>
  )
}

function BudgetProgressHero({
  progress,
  paceMarker,
  criticalRisk,
  avatarUrl,
  avatarLabel,
  isLoading,
  kpiRow,
}: {
  progress: number | null
  paceMarker?: number | null
  criticalRisk?: boolean
  avatarUrl?: string | null
  avatarLabel: string
  isLoading?: boolean
  kpiRow?: ReactNode
}) {
  const size = 132
  const center = size / 2
  const tickInnerRadius = 58
  const tickOuterRadius = 64
  const normalizedProgress =
    progress != null && Number.isFinite(progress) ? Math.max(0, progress) : null
  const ringProgress = Math.min(normalizedProgress ?? 0, 100) / 100
  const normalizedPaceMarker =
    paceMarker != null && Number.isFinite(paceMarker)
      ? Math.min(1, Math.max(0, paceMarker / 100))
      : null
  const filledTicks = Math.round(ringProgress * BUDGET_RING_TICK_COUNT)
  const paceMarkerTick =
    normalizedPaceMarker == null
      ? null
      : Math.min(
          BUDGET_RING_TICK_COUNT - 1,
          Math.max(0, Math.round(normalizedPaceMarker * BUDGET_RING_TICK_COUNT) - 1)
        )
  const displayProgress =
    normalizedProgress == null
      ? '—'
      : new Intl.NumberFormat('en-HK', { maximumFractionDigits: 1 }).format(normalizedProgress)
  const initial = avatarLabel.trim().slice(0, 1).toUpperCase() || '?'

  return (
    <section
      className="overflow-hidden rounded-[18px] bg-gradient-to-b from-zinc-100 to-white p-4 text-card-foreground shadow-[0_0_0_1px_rgba(0,0,0,0.035),0_1px_2px_rgba(0,0,0,0.018)]"
      aria-label="Profile budget progress"
    >
      <h2 className="flex items-center gap-1.5 text-[16px] font-medium tracking-[-0.02em] text-zinc-950">
        <HugeiconsIcon
          icon={UserCircleIcon}
          size={15}
          strokeWidth={1.7}
          className="shrink-0 text-zinc-500"
          aria-hidden
        />
        Profile
      </h2>
      <div className="flex flex-col items-start gap-6 py-4 sm:flex-row sm:items-center sm:gap-7">
        <div
          className="relative flex size-[132px] shrink-0 items-center justify-center"
          role="img"
          aria-label={budgetRingAriaLabel({
            progress: normalizedProgress == null ? null : ringProgress,
            filledTicks,
            paceMarker: normalizedPaceMarker,
          })}
        >
          <svg viewBox={`0 0 ${size} ${size}`} className="absolute inset-0 size-full" aria-hidden>
            <title>Monthly budget circular pace</title>
            {BUDGET_RING_TICKS.map((tick) => {
              return (
                <line
                  key={`budget-ring-tick-${tick}`}
                  x1={center}
                  y1={center - tickOuterRadius}
                  x2={center}
                  y2={center - tickInnerRadius}
                  stroke={budgetRingTickColor({
                    tick,
                    filledTicks,
                    paceMarkerTick,
                    criticalRisk,
                  })}
                  strokeWidth={2}
                  strokeLinecap="round"
                  transform={`rotate(${(tick / BUDGET_RING_TICK_COUNT) * 360} ${center} ${center})`}
                />
              )
            })}
          </svg>
          <Avatar className="size-[108px] border border-white/80 bg-zinc-100 shadow-sm">
            {avatarUrl ? (
              <AvatarImage src={avatarUrl} alt={`${avatarLabel} avatar`} className="object-cover" />
            ) : null}
            <AvatarFallback className="bg-zinc-100 text-[30px] font-medium text-zinc-600">
              {initial}
            </AvatarFallback>
          </Avatar>
        </div>

        <div className="min-w-0 text-center sm:text-left">
          {isLoading ? (
            <>
              <Skeleton className="mx-auto h-16 w-40 rounded-lg sm:mx-0" />
              <Skeleton className="mx-auto mt-3 h-5 w-48 rounded-md sm:mx-0" />
            </>
          ) : (
            <>
              <div className="flex items-baseline justify-center gap-1 text-zinc-950 sm:justify-start">
                <span
                  className="font-normal tracking-[-0.055em] tabular-nums"
                  style={{ fontSize: 48, lineHeight: 1 }}
                >
                  {displayProgress}
                </span>
                {normalizedProgress == null ? null : (
                  <span
                    className="font-normal text-zinc-700"
                    style={{ fontSize: 20, lineHeight: 1 }}
                  >
                    %
                  </span>
                )}
              </div>
              <p
                className="mt-3 font-normal tracking-[-0.02em] text-zinc-500"
                style={{ fontSize: 14, lineHeight: 1.35 }}
              >
                Monthly budget used
              </p>
            </>
          )}
        </div>
      </div>
      {kpiRow}
    </section>
  )
}

function ExpertAutomationCard({
  item,
  skills,
  onOpen,
}: {
  item: OverviewAutomationExpert
  skills: AutomationSkill[]
  onOpen?: (item: OverviewAutomationExpert) => void
}) {
  const profile = automationExpertIdentity(item.automation)
  const finding = previewText(item.automation, item.run, item.preview)
  const labels = skillLabels(item.automation, skills)

  if (item.isLoading) {
    return (
      <VestryCard
        padding="md"
        data-expert-card
        className={cn(
          EXPERT_CARD_WIDTH_CLASS,
          'min-h-44 shrink-0 snap-start',
          OVERVIEW_CARD_EDGE_CLASS
        )}
      >
        <div className="flex h-full flex-col">
          <div className="flex items-center gap-4">
            <Skeleton className="size-10 rounded-full" />
            <div className="space-y-0.5">
              <Skeleton className="h-3.5 w-36" />
              <Skeleton className="h-3 w-24" />
            </div>
          </div>
          <div className="mt-4 space-y-2">
            <Skeleton className="h-3.5 w-full" />
            <Skeleton className="h-3.5 w-4/5" />
          </div>
          <div className="-mx-4 -mb-4 mt-auto bg-zinc-50/70 px-4 py-3">
            <div className="flex gap-1.5">
              <Skeleton className="h-5 w-24 rounded-full" />
              <Skeleton className="h-5 w-20 rounded-full" />
            </div>
          </div>
        </div>
      </VestryCard>
    )
  }

  return (
    <VestryCard
      data-expert-card
      className={cn(
        EXPERT_CARD_WIDTH_CLASS,
        'group shrink-0 snap-start transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-px hover:shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_2px_6px_rgba(0,0,0,0.035)]',
        OVERVIEW_CARD_EDGE_CLASS
      )}
    >
      <button
        type="button"
        onClick={() => onOpen?.(item)}
        className="flex h-full min-h-44 w-full origin-center flex-col rounded-[18px] text-left transition-transform duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-inset active:scale-[0.96]"
        aria-label={`Open ${item.automation.name}`}
      >
        <div className="flex items-center gap-4 px-4 pt-4">
          <AutomationPersonaAvatar automation={item.automation} className="size-10" />
          <div className="min-w-0 flex-1">
            <span className="block truncate text-[14px] font-medium tracking-[-0.015em] text-zinc-950">
              {profile.name}
            </span>
            <span className="vestry-type-xs mt-0.5 block truncate leading-none text-zinc-400">
              {item.run ? (
                <time dateTime={item.run.updated_at}>
                  Last run {formatRunTime(item.run.updated_at)}
                </time>
              ) : (
                'Not run yet'
              )}
            </span>
          </div>
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={14}
            strokeWidth={1.8}
            className="translate-x-px shrink-0 text-zinc-700 transition-transform duration-200 ease-out group-hover:translate-x-1"
            aria-hidden
          />
        </div>

        {item.isPreviewLoading ? (
          <div className="mt-4 px-4 pb-4">
            <div className="space-y-2">
              <Skeleton className="block h-3.5 w-full" />
              <Skeleton className="block h-3.5 w-4/5" />
            </div>
          </div>
        ) : (
          <div className="mt-4 px-4 pb-4">
            <p className="line-clamp-2 text-[13px] leading-5 text-pretty text-zinc-500">
              {finding}
            </p>
          </div>
        )}

        <div className="mt-auto w-full bg-zinc-50/70 px-4 py-3">
          <div className="flex min-w-0 flex-wrap gap-1.5">
            {labels.map((label) => (
              <VestryStatusPill
                key={label}
                icon={
                  <span className="flex size-4 shrink-0 items-center justify-center rounded-full bg-zinc-100 text-zinc-500">
                    <GitBranch className="size-2.5" strokeWidth={1.8} aria-hidden />
                  </span>
                }
                className="h-7 max-w-full gap-1.5 border-zinc-200 bg-white py-0 pl-1 pr-2.5 text-[12px] leading-4 text-zinc-400 shadow-none hover:bg-white"
                title={label}
              >
                <span className="truncate !text-[12px] !leading-4 !text-zinc-400">{label}</span>
              </VestryStatusPill>
            ))}
          </div>
        </div>
      </button>
    </VestryCard>
  )
}

export type OverviewExpertTeamViewProps = {
  experts: OverviewAutomationExpert[]
  skills?: AutomationSkill[]
  isLoading?: boolean
  className?: string
  onOpenExpert?: (item: OverviewAutomationExpert) => void
}

export function OverviewExpertTeamView({
  experts,
  skills = [],
  isLoading = false,
  className,
  onOpenExpert,
}: OverviewExpertTeamViewProps) {
  const carouselRef = useRef<HTMLDivElement>(null)

  const scrollExperts = (direction: -1 | 1) => {
    const carousel = carouselRef.current
    const firstCard = carousel?.querySelector<HTMLElement>('[data-expert-card]')
    if (!carousel || !firstCard) return
    const gap = Number.parseFloat(window.getComputedStyle(carousel).columnGap) || 0
    carousel.scrollBy({
      left: direction * (firstCard.getBoundingClientRect().width + gap),
      behavior: 'smooth',
    })
  }

  if (isLoading) {
    return (
      <section className={cn('min-w-0', className)} aria-labelledby="expert-team-heading">
        <Skeleton className="h-[15rem] rounded-[18px]" />
      </section>
    )
  }

  return (
    <section className={cn('min-w-0', className)} aria-labelledby="expert-team-heading">
      <div className="mb-3 flex items-center justify-between gap-4">
        <div className="flex items-center gap-2">
          <h2
            id="expert-team-heading"
            className="text-[16px] font-medium tracking-[-0.02em] text-zinc-950"
          >
            Your expert team
          </h2>
          <span className="flex h-5 min-w-5 items-center justify-center rounded-full bg-zinc-950 px-1.5 text-[10px] font-medium text-white">
            {experts.length}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={() => scrollExperts(-1)}
            className="size-10 rounded-xl text-zinc-500 hover:bg-zinc-100 hover:text-zinc-950"
            aria-label="Previous experts"
          >
            <HugeiconsIcon icon={ArrowLeft01Icon} size={16} strokeWidth={1.8} />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={() => scrollExperts(1)}
            className="size-10 rounded-xl text-zinc-500 hover:bg-zinc-100 hover:text-zinc-950"
            aria-label="Next experts"
          >
            <HugeiconsIcon icon={ArrowRight01Icon} size={16} strokeWidth={1.8} />
          </Button>
        </div>
      </div>

      <div
        ref={carouselRef}
        className="scrollbar-hide -mx-2 -mt-2 flex snap-x snap-mandatory scroll-px-2 gap-3 overflow-x-auto px-2 pb-3 pt-4 scroll-smooth"
      >
        {experts.map((item) => (
          <ExpertAutomationCard
            key={item.automation.id}
            item={item}
            skills={skills}
            onOpen={onOpenExpert}
          />
        ))}
        <VestryCard
          padding="md"
          className="w-48 shrink-0 snap-start border border-dashed border-border shadow-none"
        >
          <Link
            to={`/chat?new=1&prefill=${encodeURIComponent(
              automationCreateAiPrefill(
                'Help me create another financial expert for my Overview. Ask what role it should own, then choose the right skills and schedule for its Automation.'
              )
            )}`}
            className="group flex min-h-[8rem] flex-col items-center justify-center gap-3 text-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
          >
            <Plus className="size-5 text-zinc-400" strokeWidth={1.6} aria-hidden />
            <span className="block text-[13px] font-medium text-zinc-400">
              Shape another expert
            </span>
          </Link>
        </VestryCard>
      </div>
    </section>
  )
}

export type OverviewAutomationPreviewViewProps = {
  automations: Automation[]
  automation: Automation | null
  run: AutomationRun | null
  preview: AutomationRunPreview | null
  experts?: OverviewAutomationExpert[]
  skills?: AutomationSkill[]
  isLoading?: boolean
  isPreviewLoading?: boolean
  budgetProgress?: number | null
  budgetPaceMarker?: number | null
  budgetCriticalRisk?: boolean
  isBudgetLoading?: boolean
  avatarUrl?: string | null
  avatarLabel?: string
  className?: string
  kpiRow?: ReactNode
  /** When false, only the budget hero / KPI row render (expert team is placed elsewhere). */
  showExpertTeam?: boolean
  onOpenExpert?: (item: OverviewAutomationExpert) => void
}

export function OverviewAutomationPreviewView({
  automations,
  automation,
  run,
  preview,
  experts,
  skills = [],
  isLoading = false,
  isPreviewLoading = false,
  budgetProgress = null,
  budgetPaceMarker = null,
  budgetCriticalRisk = false,
  isBudgetLoading = false,
  avatarUrl,
  avatarLabel = 'User',
  className,
  kpiRow,
  showExpertTeam = true,
  onOpenExpert,
}: OverviewAutomationPreviewViewProps) {
  const resolvedExperts =
    experts ??
    automations.map((item) => ({
      automation: item,
      run: item.id === automation?.id ? run : null,
      preview: item.id === automation?.id ? preview : null,
      isPreviewLoading: item.id === automation?.id && isPreviewLoading,
    }))

  if (isLoading) {
    return (
      <section className={cn('space-y-6', className)} aria-label="Automation overview">
        <Skeleton className="h-[20rem] rounded-[22px]" />
        {showExpertTeam ? <Skeleton className="h-[15rem] rounded-[18px]" /> : null}
      </section>
    )
  }

  return (
    <section
      className={cn('min-w-0', showExpertTeam && 'space-y-7', className)}
      aria-label="Automation overview"
    >
      <BudgetProgressHero
        progress={budgetProgress}
        paceMarker={budgetPaceMarker}
        criticalRisk={budgetCriticalRisk}
        avatarUrl={avatarUrl}
        avatarLabel={avatarLabel}
        isLoading={isBudgetLoading}
        kpiRow={kpiRow}
      />

      {showExpertTeam ? (
        <OverviewExpertTeamView
          experts={resolvedExperts}
          skills={skills}
          onOpenExpert={onOpenExpert}
        />
      ) : null}
    </section>
  )
}

function useOverviewExpertTeamState() {
  const navigate = useNavigate()
  const automationsQuery = useAutomations()
  const skillsQuery = useAutomationSkills()
  const automations = automationsQuery.data ?? []

  const runQueries = useQueries({
    queries: automations.map((automation) => ({
      queryKey: automationKeys.runs(automation.id),
      queryFn: () => listAutomationRuns(automation.id),
      enabled: Boolean(automation.id),
      refetchInterval: 60_000,
    })),
  })
  const runs = runQueries.map((query) => latestRun(query.data))
  const sessionIds = runs.map((run) => run?.attempts.at(-1)?.session_id ?? '')
  const previewQueries = useQueries({
    queries: sessionIds.map((sessionId, index) => ({
      queryKey: automationKeys.runPreview(sessionId),
      queryFn: () => getAutomationRunPreview(sessionId),
      enabled: Boolean(sessionId),
      refetchInterval:
        runs[index]?.status === 'queued' || runs[index]?.status === 'running' ? 5_000 : false,
    })),
  })
  const expertItems: OverviewAutomationExpert[] = automations.map((automation, index) => ({
    automation,
    run: runs[index] ?? null,
    preview: previewQueries[index]?.data ?? null,
    isLoading: runQueries[index]?.isLoading,
    isPreviewLoading: Boolean(sessionIds[index]) && previewQueries[index]?.isLoading,
  }))
  const automation = useMemo(() => {
    return automations.find((item) => item.status === 'active') ?? automations[0] ?? null
  }, [automations])
  const briefing = expertItems.find((item) => item.automation.id === automation?.id) ?? null
  const markReviewed = useMarkAutomationRunReviewed()

  const openExpert = async (item: OverviewAutomationExpert) => {
    const sessionId = item.run?.attempts.at(-1)?.session_id
    if (!sessionId) {
      navigate(`/automations/${encodeURIComponent(item.automation.id)}`)
      return
    }
    if (item.run && !item.run.reviewed_at) {
      try {
        await markReviewed.mutateAsync(item.run.id)
      } catch {
        // Opening the result is more important than the unread marker.
      }
    }
    navigate(`/chat?session=${encodeURIComponent(sessionId)}`)
  }

  return {
    automations,
    automation,
    briefing,
    expertItems,
    skills: skillsQuery.data ?? [],
    isLoading: automationsQuery.isLoading,
    openExpert,
  }
}

export function OverviewExpertTeam({ className }: { className?: string }) {
  const { expertItems, skills, isLoading, openExpert } = useOverviewExpertTeamState()

  return (
    <OverviewExpertTeamView
      experts={expertItems}
      skills={skills}
      isLoading={isLoading}
      className={className}
      onOpenExpert={(item) => void openExpert(item)}
    />
  )
}

export function OverviewAutomationPreview({
  className,
  kpiRow,
  showExpertTeam = true,
}: {
  className?: string
  kpiRow?: ReactNode
  showExpertTeam?: boolean
}) {
  const { me } = useUserAuth()
  const timezone = useProfileTimezone()
  const currentBudgetMonth = getCurrentBudgetMonthValue(timezone)
  const budgetPlanQuery = useBudgetPlan(currentBudgetMonth)
  const { automations, automation, briefing, expertItems, skills, isLoading, openExpert } =
    useOverviewExpertTeamState()

  return (
    <OverviewAutomationPreviewView
      automations={automations}
      automation={automation}
      run={briefing?.run ?? null}
      preview={briefing?.preview ?? null}
      experts={expertItems}
      skills={skills}
      isLoading={showExpertTeam && isLoading}
      isPreviewLoading={briefing?.isPreviewLoading}
      budgetProgress={
        budgetPlanQuery.data?.availability === 'available'
          ? budgetPlanQuery.data.pace.actual_pct
          : null
      }
      budgetPaceMarker={
        budgetPlanQuery.data?.availability === 'available'
          ? budgetPlanQuery.data.pace.expected_pct
          : null
      }
      budgetCriticalRisk={
        budgetPlanQuery.data?.availability === 'available' &&
        budgetPlanQuery.data.pace.historical_risk_band === 'critical'
      }
      isBudgetLoading={budgetPlanQuery.isLoading}
      avatarUrl={me?.avatarUrl}
      avatarLabel={me?.displayName?.trim() || me?.username || 'User'}
      className={className}
      kpiRow={kpiRow}
      showExpertTeam={showExpertTeam}
      onOpenExpert={(item) => void openExpert(item)}
    />
  )
}
