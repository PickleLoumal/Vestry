import expertBackgroundAmber from '@/assets/quant/expert-backgrounds/amber.jpg'
import expertBackgroundAqua from '@/assets/quant/expert-backgrounds/aqua.jpg'
import expertBackgroundBlue from '@/assets/quant/expert-backgrounds/blue.jpg'
import expertBackgroundLavender from '@/assets/quant/expert-backgrounds/lavender.jpg'
import expertBackgroundMistAmber from '@/assets/quant/expert-backgrounds/mist-amber.jpg'
import expertBackgroundMistAqua from '@/assets/quant/expert-backgrounds/mist-aqua.jpg'
import expertBackgroundMistBlue from '@/assets/quant/expert-backgrounds/mist-blue.jpg'
import expertBackgroundMistLavender from '@/assets/quant/expert-backgrounds/mist-lavender.jpg'
import expertBackgroundMistOlive from '@/assets/quant/expert-backgrounds/mist-olive.jpg'
import expertBackgroundMistRose from '@/assets/quant/expert-backgrounds/mist-rose.jpg'
import expertBackgroundMistSlate from '@/assets/quant/expert-backgrounds/mist-slate.jpg'
import expertBackgroundMistTaupe from '@/assets/quant/expert-backgrounds/mist-taupe.jpg'
import expertBackgroundRose from '@/assets/quant/expert-backgrounds/rose.jpg'
import expertBackgroundSage from '@/assets/quant/expert-backgrounds/sage.jpg'
import expertBackgroundSand from '@/assets/quant/expert-backgrounds/sand.jpg'
import expertBackgroundSlate from '@/assets/quant/expert-backgrounds/slate.jpg'
import { moneyDisplayString } from '@/components/common/MoneyParts'
import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import { Skeleton } from '@/components/ui/skeleton'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { automationCreateAiPrefill } from '@/features/automations/AutomationCreateMenu'
import { listAutomationRuns } from '@/features/automations/api'
import {
  automationKeys,
  useAutomations,
  useMarkAutomationRunReviewed,
} from '@/features/automations/hooks'
import type { Automation, AutomationRun, AutomationRunPreview } from '@/features/automations/types'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import { PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueries } from '@tanstack/react-query'
import { formatDistanceToNow } from 'date-fns'
import { type ReactNode, useMemo, useRef } from 'react'
import { Link, useNavigate } from 'react-router'
import { OverviewSectionTitle } from './OverviewSectionTitle'
import { getCurrentBudgetMonthValue } from './overviewBudgetPeriod'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'

const EXPERT_CARD_WIDTH_CLASS = 'w-[85%] sm:w-[calc((100%-0.75rem)/2)] xl:w-[calc((100%-1.5rem)/3)]'
const EXPERT_TEAM_BACKGROUNDS = [
  expertBackgroundSage,
  expertBackgroundBlue,
  expertBackgroundSand,
  expertBackgroundLavender,
  expertBackgroundRose,
  expertBackgroundAqua,
  expertBackgroundAmber,
  expertBackgroundSlate,
  expertBackgroundMistAqua,
  expertBackgroundMistBlue,
  expertBackgroundMistLavender,
  expertBackgroundMistTaupe,
  expertBackgroundMistRose,
  expertBackgroundMistOlive,
  expertBackgroundMistSlate,
  expertBackgroundMistAmber,
] as const
const BUDGET_RING_TICK_COUNT = 96
const BUDGET_RING_TICKS = Array.from({ length: BUDGET_RING_TICK_COUNT }, (_, tick) => tick)
const BUDGET_RING_EMPTY_FILL = 'rgba(228, 228, 231, 0.7)'
const BUDGET_RING_MARKER_FILL = '#f2b705'
const BUDGET_RING_CRITICAL_FILL = '#dc2626'
const BUDGET_MONEY_FORMAT = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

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

function expertUpdatedAtMs(item: OverviewAutomationExpert): number {
  const raw = item.run?.updated_at
  if (!raw) return 0
  const time = new Date(raw).getTime()
  return Number.isNaN(time) ? 0 : time
}

/** Newest run first; experts that have never run stay at the end. */
export function sortExpertsByUpdatedAt(
  experts: OverviewAutomationExpert[]
): OverviewAutomationExpert[] {
  return [...experts].sort((left, right) => expertUpdatedAtMs(right) - expertUpdatedAtMs(left))
}

function formatRunTime(value: string | null | undefined) {
  if (!value) return 'Not run yet'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return formatDistanceToNow(date, { addSuffix: true })
}

function expertCardTitle(
  automation: Automation,
  run: AutomationRun | null,
  preview: AutomationRunPreview | null
) {
  if (preview?.title.trim()) return preview.title.trim()
  if (run?.status === 'running' || run?.status === 'queued') {
    return 'Review in progress'
  }
  if (run?.status === 'needs_approval') {
    return 'Your decision is needed'
  }
  if (run?.status === 'failed') {
    return 'The latest review did not complete'
  }
  return automation.name
}

function AutomationExpertCover({ backgroundIndex }: { backgroundIndex: number }) {
  const background =
    EXPERT_TEAM_BACKGROUNDS[backgroundIndex % EXPERT_TEAM_BACKGROUNDS.length] ??
    expertBackgroundSage
  return (
    <div className="relative h-40 w-full shrink-0 overflow-hidden bg-zinc-100" aria-hidden>
      <div
        className="absolute inset-0 scale-[1.05] bg-cover bg-center bg-no-repeat"
        style={{ backgroundImage: `url("${background}")` }}
      />
    </div>
  )
}

function BudgetProgressHero({
  progress,
  spentAmount,
  budgetAmount,
  currency,
  paceMarker,
  criticalRisk,
  avatarUrl,
  avatarLabel,
  isLoading,
  kpiRow,
}: {
  progress: number | null
  spentAmount?: number | null
  budgetAmount?: number | null
  currency?: string | null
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
  const amountProgress =
    spentAmount != null &&
    Number.isFinite(spentAmount) &&
    budgetAmount != null &&
    Number.isFinite(budgetAmount)
      ? `${moneyDisplayString(spentAmount, currency, BUDGET_MONEY_FORMAT)} / ${moneyDisplayString(
          budgetAmount,
          currency,
          BUDGET_MONEY_FORMAT
        )}`
      : '— / —'
  const initial = avatarLabel.trim().slice(0, 1).toUpperCase() || '?'

  return (
    <section className="min-w-0" aria-label="Profile budget overview">
      <div className="min-w-0" aria-label="Profile budget progress">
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
                <AvatarImage
                  src={avatarUrl}
                  alt={`${avatarLabel} avatar`}
                  className="object-cover"
                />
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
                  {amountProgress}
                </p>
              </>
            )}
          </div>
        </div>
        {kpiRow ? (
          <section className="mt-2 min-w-0" aria-labelledby="overview-financial-snapshot-heading">
            <OverviewSectionTitle id="overview-financial-snapshot-heading">
              Financial snapshot
            </OverviewSectionTitle>
            {kpiRow}
          </section>
        ) : null}
      </div>
    </section>
  )
}

function ExpertAutomationCard({
  item,
  backgroundIndex,
  onOpen,
}: {
  item: OverviewAutomationExpert
  backgroundIndex: number
  onOpen?: (item: OverviewAutomationExpert) => void
}) {
  const title = expertCardTitle(item.automation, item.run, item.preview)
  const summary = item.preview?.summary.trim() || null

  if (item.isLoading) {
    return (
      <VestryCard
        data-expert-card
        className={cn(
          EXPERT_CARD_WIDTH_CLASS,
          'shrink-0 snap-start overflow-hidden',
          OVERVIEW_OUTER_CARD_SHADOW_CLASS
        )}
      >
        <Skeleton className="h-40 w-full rounded-none" />
        <div className="flex min-h-48 flex-col p-4">
          <div className="space-y-2">
            <Skeleton className="h-5 w-full" />
            <Skeleton className="h-5 w-4/5" />
            <Skeleton className="mt-3 h-3.5 w-full" />
            <Skeleton className="h-3.5 w-3/4" />
          </div>
          <div className="mt-auto flex items-center gap-2 pt-4">
            <Skeleton className="size-6 rounded-full" />
            <Skeleton className="h-3 w-32" />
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
        'group shrink-0 snap-start overflow-hidden transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-px hover:shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_6px_18px_rgba(0,0,0,0.06)]',
        OVERVIEW_OUTER_CARD_SHADOW_CLASS
      )}
    >
      <button
        type="button"
        onClick={() => onOpen?.(item)}
        className="flex h-full w-full origin-center flex-col rounded-[18px] text-left transition-transform duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-inset active:scale-[0.98]"
        aria-label={`Open ${title}`}
      >
        <AutomationExpertCover backgroundIndex={backgroundIndex} />

        <div className="flex min-h-48 w-full flex-1 flex-col p-4">
          {item.isPreviewLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-5 w-full" />
              <Skeleton className="h-5 w-4/5" />
              <Skeleton className="mt-3 h-3.5 w-full" />
              <Skeleton className="h-3.5 w-3/4" />
            </div>
          ) : (
            <>
              <h3 className="line-clamp-2 text-[20px] leading-[1.25] font-medium tracking-[-0.025em] text-pretty text-zinc-950">
                {title}
              </h3>
              {summary ? (
                <p className="mt-2 line-clamp-3 text-[13px] leading-[1.45] tracking-[-0.01em] text-pretty text-zinc-500">
                  {summary}
                </p>
              ) : null}
            </>
          )}

          <div className="mt-auto flex min-w-0 items-center gap-2 pt-4">
            <span className="min-w-0 flex-1 truncate text-[12px] text-zinc-500">
              {item.automation.name}
            </span>
            <span className="shrink-0 text-[11px] text-zinc-400">
              {item.run ? (
                <time dateTime={item.run.updated_at}>{formatRunTime(item.run.updated_at)}</time>
              ) : (
                'Not run yet'
              )}
            </span>
            <HugeiconsIcon
              icon={ArrowRight01Icon}
              size={14}
              strokeWidth={1.8}
              className="translate-x-px shrink-0 text-zinc-500 transition-transform duration-200 ease-out group-hover:translate-x-1"
              aria-hidden
            />
          </div>
        </div>
      </button>
    </VestryCard>
  )
}

export type OverviewExpertTeamViewProps = {
  experts: OverviewAutomationExpert[]
  isLoading?: boolean
  className?: string
  onOpenExpert?: (item: OverviewAutomationExpert) => void
}

export function OverviewExpertTeamView({
  experts,
  isLoading = false,
  className,
  onOpenExpert,
}: OverviewExpertTeamViewProps) {
  const carouselRef = useRef<HTMLDivElement>(null)
  const sortedExperts = useMemo(() => sortExpertsByUpdatedAt(experts), [experts])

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
      <OverviewSectionTitle id="expert-team-heading">Your expert team</OverviewSectionTitle>

      <div
        ref={carouselRef}
        className="scrollbar-hide -mx-2 -mt-1 flex snap-x snap-mandatory scroll-px-2 gap-3 overflow-x-auto px-2 pb-3 pt-1 scroll-smooth"
      >
        {sortedExperts.map((item, index) => (
          <ExpertAutomationCard
            key={item.automation.id}
            item={item}
            backgroundIndex={index}
            onOpen={onOpenExpert}
          />
        ))}
        <VestryCard
          className={cn(
            'w-48 shrink-0 snap-start border border-dashed border-border',
            OVERVIEW_OUTER_CARD_SHADOW_CLASS
          )}
        >
          <Link
            to={`/chat?new=1&prefill=${encodeURIComponent(
              automationCreateAiPrefill(
                'Help me create another financial expert for my Overview. Ask what role it should own, then choose the right skills and schedule for its Automation.'
              )
            )}`}
            className="group flex h-full min-h-[19rem] flex-col items-center justify-center gap-3 rounded-[18px] text-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
          >
            <HugeiconsIcon
              icon={PlusSignIcon}
              size={18}
              strokeWidth={1.7}
              className="text-zinc-400"
              aria-hidden
            />
            <span className="block text-[13px] font-medium text-zinc-400">
              Shape another expert
            </span>
          </Link>
        </VestryCard>
      </div>

      <div className="mt-1 flex items-center justify-between">
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={() => scrollExperts(-1)}
          className="relative size-8 rounded-full border border-zinc-200/80 text-zinc-500 after:absolute after:-inset-1 after:content-[''] hover:bg-zinc-100 hover:text-zinc-950"
          aria-label="Previous experts"
        >
          <HugeiconsIcon icon={ArrowLeft01Icon} size={14} strokeWidth={1.8} />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={() => scrollExperts(1)}
          className="relative size-8 rounded-full border border-zinc-200/80 text-zinc-500 after:absolute after:-inset-1 after:content-[''] hover:bg-zinc-100 hover:text-zinc-950"
          aria-label="Next experts"
        >
          <HugeiconsIcon icon={ArrowRight01Icon} size={14} strokeWidth={1.8} />
        </Button>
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
  isLoading?: boolean
  isPreviewLoading?: boolean
  budgetProgress?: number | null
  budgetSpentAmount?: number | null
  budgetTotalAmount?: number | null
  budgetCurrency?: string | null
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
  isLoading = false,
  isPreviewLoading = false,
  budgetProgress = null,
  budgetSpentAmount = null,
  budgetTotalAmount = null,
  budgetCurrency = null,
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
        spentAmount={budgetSpentAmount}
        budgetAmount={budgetTotalAmount}
        currency={budgetCurrency}
        paceMarker={budgetPaceMarker}
        criticalRisk={budgetCriticalRisk}
        avatarUrl={avatarUrl}
        avatarLabel={avatarLabel}
        isLoading={isBudgetLoading}
        kpiRow={kpiRow}
      />

      {showExpertTeam ? (
        <OverviewExpertTeamView experts={resolvedExperts} onOpenExpert={onOpenExpert} />
      ) : null}
    </section>
  )
}

function useOverviewExpertTeamState() {
  const navigate = useNavigate()
  const automationsQuery = useAutomations()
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
  const expertItems: OverviewAutomationExpert[] = automations.map((automation, index) => {
    const run = runs[index] ?? null
    return {
      automation,
      run,
      preview: run?.result ?? null,
      isLoading: runQueries[index]?.isLoading,
      isPreviewLoading: Boolean(run) && (run?.status === 'queued' || run?.status === 'running'),
    }
  })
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
    isLoading: automationsQuery.isLoading,
    openExpert,
  }
}

export function OverviewExpertTeam({ className }: { className?: string }) {
  const { expertItems, isLoading, openExpert } = useOverviewExpertTeamState()

  return (
    <OverviewExpertTeamView
      experts={expertItems}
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
  const budgetPlan =
    budgetPlanQuery.data?.availability === 'available' ? budgetPlanQuery.data : null
  const { automations, automation, briefing, expertItems, isLoading, openExpert } =
    useOverviewExpertTeamState()

  return (
    <OverviewAutomationPreviewView
      automations={automations}
      automation={automation}
      run={briefing?.run ?? null}
      preview={briefing?.preview ?? null}
      experts={expertItems}
      isLoading={showExpertTeam && isLoading}
      isPreviewLoading={briefing?.isPreviewLoading}
      budgetProgress={budgetPlan?.pace.actual_pct ?? null}
      budgetSpentAmount={budgetPlan?.spent ?? null}
      budgetTotalAmount={budgetPlan?.total_amount ?? null}
      budgetCurrency={budgetPlan?.currency ?? null}
      budgetPaceMarker={budgetPlan?.pace.expected_pct ?? null}
      budgetCriticalRisk={budgetPlan?.pace.historical_risk_band === 'critical'}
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
