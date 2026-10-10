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
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import { Skeleton } from '@/components/ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { automationCreateAiPrefill } from '@/features/automations/AutomationCreateMenu'
import { useAutomationRunQueries, useAutomations } from '@/features/automations/hooks'
import type { Automation, AutomationRun, AutomationRunPreview } from '@/features/automations/types'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { formatDistanceToNow } from 'date-fns'
import { type ReactNode, useMemo, useRef } from 'react'
import { Link, useNavigate } from 'react-router'
import { OverviewSectionTitle } from './OverviewSectionTitle'
import { getCurrentBudgetMonthValue } from './overviewBudgetPeriod'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'

const EXPERT_CARD_WIDTH_CLASS = 'w-[85%] sm:w-[calc((100%-0.75rem)/2)] xl:w-[calc((100%-1.5rem)/3)]'
const EXPERT_SURFACE_RADIUS_CLASS =
  'rounded-[18px] supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle]'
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
const BUDGET_RING_EMPTY_FILL = 'color-mix(in srgb, var(--progress-track) 70%, transparent)'
const BUDGET_RING_MARKER_FILL = '#f2b705'
const BUDGET_RING_PROJECTED_FILL = '#8b7cf0'
const BUDGET_RING_CRITICAL_FILL = '#dc2626'
function budgetRingTickFill(filledIndex: number, filledCount: number): string {
  if (filledCount <= 0) return BUDGET_RING_EMPTY_FILL
  const position = filledIndex / Math.max(filledCount - 1, 1)
  if (position < 0.35) return '#5a9a88'
  if (position < 0.7) return '#6dad95'
  return '#77bba6'
}

function budgetRingTickIndex(ratio: number): number {
  return Math.min(
    BUDGET_RING_TICK_COUNT - 1,
    Math.max(0, Math.round(ratio * BUDGET_RING_TICK_COUNT) - 1)
  )
}

function budgetRingTickColor({
  tick,
  filledTicks,
  paceMarkerTick,
  projectedMarkerTick,
  projectedOverBudget,
  criticalRisk,
}: {
  tick: number
  filledTicks: number
  paceMarkerTick: number | null
  projectedMarkerTick: number | null
  projectedOverBudget: boolean
  criticalRisk?: boolean
}): string {
  if (tick === projectedMarkerTick) {
    return projectedOverBudget ? BUDGET_RING_CRITICAL_FILL : BUDGET_RING_PROJECTED_FILL
  }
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
  projectedMarker,
  projectedOverBudget,
}: {
  progress: number | null
  filledTicks: number
  paceMarker: number | null
  projectedMarker: number | null
  projectedOverBudget: boolean
}): string {
  if (progress == null) return 'Monthly budget progress unavailable'
  const paceLabel =
    paceMarker == null ? '' : `, pace marker at ${(paceMarker * 100).toFixed(0)} percent`
  const projectedLabel =
    projectedMarker == null
      ? ''
      : projectedOverBudget
        ? ', projected over budget marker at end'
        : `, projected marker at ${(projectedMarker * 100).toFixed(0)} percent`
  return `About ${(progress * 100).toFixed(0)} percent; ${filledTicks} filled circular segments${paceLabel}${projectedLabel}`
}

function budgetRingMarkerPoint(tickIndex: number, size: number, radius: number) {
  const theta = (tickIndex / BUDGET_RING_TICK_COUNT) * Math.PI * 2
  return {
    left: size / 2 + radius * Math.sin(theta),
    top: size / 2 - radius * Math.cos(theta),
  }
}

export function budgetRingMarkersShouldMerge({
  paceMarkerTick,
  projectedMarkerTick,
  size,
  radius,
  minimumDistance = 24,
}: {
  paceMarkerTick: number | null
  projectedMarkerTick: number | null
  size: number
  radius: number
  minimumDistance?: number
}) {
  if (paceMarkerTick == null || projectedMarkerTick == null) return false
  const pacePoint = budgetRingMarkerPoint(paceMarkerTick, size, radius)
  const projectedPoint = budgetRingMarkerPoint(projectedMarkerTick, size, radius)
  return (
    Math.hypot(pacePoint.left - projectedPoint.left, pacePoint.top - projectedPoint.top) <
    minimumDistance
  )
}

function BudgetRingMarkerHotspot({
  tickIndex,
  size,
  radius,
  label,
  description,
}: {
  tickIndex: number
  size: number
  radius: number
  label: string
  description: ReactNode
}) {
  const point = budgetRingMarkerPoint(tickIndex, size, radius)
  return (
    <div
      className="absolute z-10 -translate-x-1/2 -translate-y-1/2"
      style={{ left: point.left, top: point.top }}
    >
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label={label}
            className="size-3 cursor-help rounded-full border-0 bg-transparent p-0 outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
          />
        </TooltipTrigger>
        <TooltipContent
          side="top"
          className="rounded-lg border border-border/80 bg-background px-2.5 py-1.5 text-[12px] font-normal leading-relaxed whitespace-normal text-strong shadow-[0_6px_18px_-10px_rgba(0,0,0,calc(0.24*var(--shadow-strength))),0_1px_5px_-3px_rgba(0,0,0,calc(0.16*var(--shadow-strength)))]"
        >
          {description}
        </TooltipContent>
      </Tooltip>
    </div>
  )
}

function BudgetRingAmountTooltip({
  title,
  amount,
  currency,
  suffix,
}: {
  title: string
  amount: number
  currency: string
  suffix?: string
}) {
  return (
    <span className="inline-flex flex-wrap items-baseline gap-x-1.5">
      <span>{title}</span>
      <span className="tabular-nums text-foreground">
        <MoneyParts amount={amount} currency={currency} options={currencyMoneyOptions(currency)} />
      </span>
      {suffix ? <span className="text-muted-foreground">{suffix}</span> : null}
    </span>
  )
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
  if (preview?.publication_availability === 'available' && preview.title?.trim()) {
    return preview.title.trim()
  }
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
    <div className="w-full shrink-0 p-3 pb-0" aria-hidden>
      <div
        className={cn(
          EXPERT_SURFACE_RADIUS_CLASS,
          'h-36 bg-muted bg-cover bg-center bg-no-repeat shadow-[0_4px_12px_-8px_rgba(0,0,0,calc(0.18*var(--shadow-strength)))]'
        )}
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
  paceMarkerAmount,
  projectedMarkerAmount,
  criticalRisk,
  avatarUrl,
  avatarLabel,
  onOpenProfile,
  isLoading,
  kpiRow,
}: {
  progress: number | null
  spentAmount?: number | null
  budgetAmount?: number | null
  currency?: string | null
  paceMarker?: number | null
  paceMarkerAmount?: number | null
  projectedMarkerAmount?: number | null
  criticalRisk?: boolean
  avatarUrl?: string | null
  avatarLabel: string
  onOpenProfile?: () => void
  isLoading?: boolean
  kpiRow?: ReactNode
}) {
  const size = 132
  const center = size / 2
  const tickInnerRadius = 58
  const tickOuterRadius = 64
  const markerRadius = (tickInnerRadius + tickOuterRadius) / 2
  const markerCurrency = currency?.trim() ?? ''
  const normalizedProgress =
    progress != null && Number.isFinite(progress) ? Math.max(0, progress) : null
  const ringProgress = Math.min(normalizedProgress ?? 0, 100) / 100
  const normalizedPaceMarker =
    paceMarker != null && Number.isFinite(paceMarker)
      ? Math.min(1, Math.max(0, paceMarker / 100))
      : null
  const projectedMarkerRatio =
    projectedMarkerAmount != null &&
    Number.isFinite(projectedMarkerAmount) &&
    budgetAmount != null &&
    Number.isFinite(budgetAmount) &&
    budgetAmount > 0
      ? projectedMarkerAmount / budgetAmount
      : null
  const projectedOverBudget = projectedMarkerRatio != null && projectedMarkerRatio > 1
  const normalizedProjectedMarker =
    projectedMarkerRatio == null ? null : Math.min(1, Math.max(0, projectedMarkerRatio))
  const filledTicks = Math.round(ringProgress * BUDGET_RING_TICK_COUNT)
  const paceMarkerTick =
    normalizedPaceMarker == null ? null : budgetRingTickIndex(normalizedPaceMarker)
  const projectedMarkerTick =
    normalizedProjectedMarker == null
      ? null
      : projectedOverBudget
        ? BUDGET_RING_TICK_COUNT - 1
        : budgetRingTickIndex(normalizedProjectedMarker)
  const markersOverlap = budgetRingMarkersShouldMerge({
    paceMarkerTick,
    projectedMarkerTick,
    size,
    radius: markerRadius,
  })
  const showPaceTooltip =
    paceMarkerTick != null &&
    paceMarkerAmount != null &&
    Number.isFinite(paceMarkerAmount) &&
    Boolean(markerCurrency)
  const showProjectedTooltip =
    projectedMarkerTick != null &&
    projectedMarkerAmount != null &&
    Number.isFinite(projectedMarkerAmount) &&
    Boolean(markerCurrency)
  const paceAriaLabel = showPaceTooltip
    ? `Expected pace ${moneyDisplayString(
        paceMarkerAmount,
        markerCurrency,
        currencyMoneyOptions(markerCurrency)
      )}`
    : null
  const projectedAriaLabel = showProjectedTooltip
    ? projectedOverBudget
      ? `Projected ${moneyDisplayString(
          projectedMarkerAmount,
          markerCurrency,
          currencyMoneyOptions(markerCurrency)
        )} over budget`
      : `Projected ${moneyDisplayString(
          projectedMarkerAmount,
          markerCurrency,
          currencyMoneyOptions(markerCurrency)
        )}`
    : null
  const paceTooltipNode =
    showPaceTooltip && paceMarkerAmount != null ? (
      <BudgetRingAmountTooltip
        title="Expected pace"
        amount={paceMarkerAmount}
        currency={markerCurrency}
      />
    ) : null
  const projectedTooltipNode =
    showProjectedTooltip && projectedMarkerAmount != null ? (
      <BudgetRingAmountTooltip
        title="Projected"
        amount={projectedMarkerAmount}
        currency={markerCurrency}
        suffix={projectedOverBudget ? 'over budget' : undefined}
      />
    ) : null
  const displayProgress =
    normalizedProgress == null
      ? '—'
      : new Intl.NumberFormat('en-HK', { maximumFractionDigits: 1 }).format(normalizedProgress)
  const amountProgress =
    currency != null &&
    spentAmount != null &&
    Number.isFinite(spentAmount) &&
    budgetAmount != null &&
    Number.isFinite(budgetAmount)
      ? `${moneyDisplayString(
          spentAmount,
          currency,
          currencyMoneyOptions(currency)
        )} / ${moneyDisplayString(budgetAmount, currency, currencyMoneyOptions(currency))}`
      : '— / —'
  const initial = avatarLabel.trim().slice(0, 1).toUpperCase() || '?'

  return (
    <section className="min-w-0" aria-label="Profile budget overview">
      <div className="min-w-0" aria-label="Profile budget progress">
        <div className="flex flex-col items-start gap-6 py-4 sm:flex-row sm:items-center sm:gap-7">
          <figure
            className="relative flex size-[132px] shrink-0 items-center justify-center"
            aria-label={budgetRingAriaLabel({
              progress: normalizedProgress == null ? null : ringProgress,
              filledTicks,
              paceMarker: normalizedPaceMarker,
              projectedMarker: normalizedProjectedMarker,
              projectedOverBudget,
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
                      projectedMarkerTick,
                      projectedOverBudget,
                      criticalRisk,
                    })}
                    strokeWidth={2}
                    strokeLinecap="round"
                    transform={`rotate(${(tick / BUDGET_RING_TICK_COUNT) * 360} ${center} ${center})`}
                  />
                )
              })}
            </svg>
            {markersOverlap &&
            paceTooltipNode &&
            projectedTooltipNode &&
            paceMarkerTick != null &&
            paceAriaLabel &&
            projectedAriaLabel ? (
              <BudgetRingMarkerHotspot
                tickIndex={paceMarkerTick}
                size={size}
                radius={markerRadius}
                label={`${paceAriaLabel}; ${projectedAriaLabel}`}
                description={
                  <>
                    <span className="block">{paceTooltipNode}</span>
                    <span className="mt-0.5 block">{projectedTooltipNode}</span>
                  </>
                }
              />
            ) : (
              <>
                {paceMarkerTick != null && paceTooltipNode && paceAriaLabel ? (
                  <BudgetRingMarkerHotspot
                    tickIndex={paceMarkerTick}
                    size={size}
                    radius={markerRadius}
                    label={paceAriaLabel}
                    description={paceTooltipNode}
                  />
                ) : null}
                {projectedMarkerTick != null && projectedTooltipNode && projectedAriaLabel ? (
                  <BudgetRingMarkerHotspot
                    tickIndex={projectedMarkerTick}
                    size={size}
                    radius={markerRadius}
                    label={projectedAriaLabel}
                    description={projectedTooltipNode}
                  />
                ) : null}
              </>
            )}
            <button
              type="button"
              aria-label="Open profile settings"
              onClick={onOpenProfile}
              className="relative rounded-full outline-none transition-transform hover:scale-[1.015] focus-visible:ring-2 focus-visible:ring-subtle focus-visible:ring-offset-2"
            >
              <Avatar className="size-[108px] border border-background/80 bg-muted shadow-sm">
                {avatarUrl ? (
                  <AvatarImage
                    src={avatarUrl}
                    alt={`${avatarLabel} avatar`}
                    className="object-cover"
                  />
                ) : null}
                <AvatarFallback className="bg-muted text-[30px] font-medium text-secondary-text">
                  {initial}
                </AvatarFallback>
              </Avatar>
            </button>
          </figure>

          <div className="min-w-0 text-center sm:text-left">
            {isLoading ? (
              <>
                <Skeleton className="mx-auto h-16 w-40 rounded-lg sm:mx-0" />
                <Skeleton className="mx-auto mt-3 h-5 w-48 rounded-md sm:mx-0" />
              </>
            ) : (
              <>
                <div className="flex items-baseline justify-center gap-1 text-foreground sm:justify-start">
                  <span
                    className="font-normal tracking-[-0.055em] tabular-nums"
                    style={{ fontSize: 48, lineHeight: 1 }}
                  >
                    {displayProgress}
                  </span>
                  {normalizedProgress == null ? null : (
                    <span
                      className="font-normal text-strong"
                      style={{ fontSize: 20, lineHeight: 1 }}
                    >
                      %
                    </span>
                  )}
                </div>
                <p
                  className="mt-3 font-normal tracking-[-0.02em] text-muted-foreground"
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
  const publicationAvailable = item.preview?.publication_availability === 'available'
  const summary = publicationAvailable ? item.preview?.summary?.trim() || null : null
  const publicationUnavailable = item.run?.status === 'succeeded' && !publicationAvailable
  const memoryFailed = item.run?.attempts.at(-1)?.memory_status === 'failed'

  if (item.isLoading) {
    return (
      <VestryCard
        data-expert-card
        className={cn(
          EXPERT_CARD_WIDTH_CLASS,
          EXPERT_SURFACE_RADIUS_CLASS,
          'shrink-0 snap-start overflow-hidden',
          OVERVIEW_OUTER_CARD_SHADOW_CLASS
        )}
      >
        <div className="w-full p-3 pb-0">
          <Skeleton className={cn(EXPERT_SURFACE_RADIUS_CLASS, 'h-36 w-full')} />
        </div>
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
        EXPERT_SURFACE_RADIUS_CLASS,
        'group shrink-0 snap-start overflow-hidden transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-px hover:shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.055),0_6px_18px_rgba(0,0,0,calc(0.06*var(--shadow-strength)))]',
        OVERVIEW_OUTER_CARD_SHADOW_CLASS
      )}
    >
      <button
        type="button"
        onClick={() => onOpen?.(item)}
        className={cn(
          EXPERT_SURFACE_RADIUS_CLASS,
          'flex h-full w-full origin-center flex-col text-left transition-transform duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle focus-visible:ring-inset active:scale-[0.98]'
        )}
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
              <h3 className="line-clamp-2 text-[20px] leading-[1.25] font-medium tracking-[-0.025em] text-pretty text-foreground">
                {title}
              </h3>
              {summary ? (
                <p className="mt-2 line-clamp-3 text-[13px] leading-[1.45] tracking-[-0.01em] text-pretty text-muted-foreground">
                  {summary}
                </p>
              ) : publicationUnavailable ? (
                <p className="mt-2 text-[13px] leading-[1.45] text-muted-foreground">
                  Quick preview unavailable. Open the full report for details.
                </p>
              ) : null}
              {memoryFailed ? (
                <p className="mt-2 text-[12px] leading-[1.4] text-amber-ink">
                  Report ready · memory was not updated
                </p>
              ) : null}
            </>
          )}

          <div className="mt-auto flex min-w-0 items-center gap-2 pt-4">
            <span className="vestry-fluid-label relative mr-auto min-w-0 truncate px-2.5 py-1 text-[12px] text-secondary-text">
              {item.automation.name}
            </span>
            <span className="shrink-0 text-[11px] text-subtle">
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
              className="translate-x-px shrink-0 text-muted-foreground transition-transform duration-200 ease-out group-hover:translate-x-1"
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
        <Skeleton className={cn(EXPERT_SURFACE_RADIUS_CLASS, 'h-[15rem]')} />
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
            EXPERT_SURFACE_RADIUS_CLASS,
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
            className={cn(
              EXPERT_SURFACE_RADIUS_CLASS,
              'group flex h-full min-h-[19rem] flex-col items-center justify-center gap-3 text-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset'
            )}
          >
            <HugeiconsIcon
              icon={PlusSignIcon}
              size={18}
              strokeWidth={1.7}
              className="text-subtle"
              aria-hidden
            />
            <span className="block text-[13px] font-medium text-subtle">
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
          className="relative size-8 rounded-full border border-border/80 text-muted-foreground after:absolute after:-inset-1 after:content-[''] hover:bg-muted hover:text-foreground"
          aria-label="Previous experts"
        >
          <HugeiconsIcon icon={ArrowLeft01Icon} size={14} strokeWidth={1.8} />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={() => scrollExperts(1)}
          className="relative size-8 rounded-full border border-border/80 text-muted-foreground after:absolute after:-inset-1 after:content-[''] hover:bg-muted hover:text-foreground"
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
  budgetPaceAmount?: number | null
  budgetProjectedAmount?: number | null
  budgetCriticalRisk?: boolean
  isBudgetLoading?: boolean
  avatarUrl?: string | null
  avatarLabel?: string
  className?: string
  kpiRow?: ReactNode
  /** When false, only the budget hero / KPI row render (expert team is placed elsewhere). */
  showExpertTeam?: boolean
  onOpenExpert?: (item: OverviewAutomationExpert) => void
  onOpenProfile?: () => void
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
  budgetPaceAmount = null,
  budgetProjectedAmount = null,
  budgetCriticalRisk = false,
  isBudgetLoading = false,
  avatarUrl,
  avatarLabel = 'User',
  className,
  kpiRow,
  showExpertTeam = true,
  onOpenExpert,
  onOpenProfile,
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
        {showExpertTeam ? (
          <Skeleton className={cn(EXPERT_SURFACE_RADIUS_CLASS, 'h-[15rem]')} />
        ) : null}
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
        paceMarkerAmount={budgetPaceAmount}
        projectedMarkerAmount={budgetProjectedAmount}
        criticalRisk={budgetCriticalRisk}
        avatarUrl={avatarUrl}
        avatarLabel={avatarLabel}
        onOpenProfile={onOpenProfile}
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

  const runQueries = useAutomationRunQueries(automations.map((automation) => automation.id))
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

  const openExpert = (item: OverviewAutomationExpert) => {
    const sessionId = item.run?.attempts.at(-1)?.session_id
    if (!sessionId) {
      navigate(`/automations/${encodeURIComponent(item.automation.id)}`)
      return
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
  const navigate = useNavigate()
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
      budgetPaceAmount={budgetPlan?.pace.expected_amount ?? null}
      budgetProjectedAmount={
        budgetPlan?.pace.status === 'past' ||
        budgetPlan?.pace.status === 'future' ||
        budgetPlan?.pace.status === 'no_budget'
          ? null
          : (budgetPlan?.pace.projected_month_end_amount ?? null)
      }
      budgetCriticalRisk={budgetPlan?.pace.historical_risk_band === 'critical'}
      isBudgetLoading={budgetPlanQuery.isLoading}
      avatarUrl={me?.avatarUrl}
      avatarLabel={me?.displayName?.trim() || me?.username || 'User'}
      onOpenProfile={() => navigate('/settings/profile')}
      className={className}
      kpiRow={kpiRow}
      showExpertTeam={showExpertTeam}
      onOpenExpert={(item) => void openExpert(item)}
    />
  )
}
