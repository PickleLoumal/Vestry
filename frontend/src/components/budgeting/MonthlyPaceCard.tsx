import { getBudgetHealthColor, isBudgetCritical } from '@/components/budgeting/BudgetHealthStatus'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME } from '@/components/ui/OverviewKpiCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { BudgetHealth, BudgetPlanPace, BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { ArrowRight01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'
import { BudgetPaceRuler } from './BudgetPaceRuler'
import { useBudgetPaceRulerGeometry } from './useBudgetPaceRulerGeometry'
import './budget-forecast-progress.css'

/** Prefill for `/chat?new=1&prefill=` when the user starts budget setup from Overview. */
export const SET_MONTHLY_BUDGET_CHAT_PREFILL =
  'Help me set a monthly budget for this month. Review my recent spending and propose a realistic total budget with category allocations I can approve.'

export function setMonthlyBudgetChatHref(): string {
  return `/chat?new=1&prefill=${encodeURIComponent(SET_MONTHLY_BUDGET_CHAT_PREFILL)}`
}

const PACE_TICK_FALLBACK_COUNT = 240
const PACE_TICK_EMPTY_FILL = 'color-mix(in srgb, var(--progress-track) 70%, transparent)'
const PACE_TICK_MARKER_FILL = '#f2b705'
const PACE_TICK_PROJECTED_FILL = '#8b7cf0'
const PACE_TICK_CRITICAL_FILL = '#dc2626'
const PACE_TICK_WIDTH = 2
const PACE_TICK_GAP = 2
const PACE_TICK_HEIGHT = 12

function formatShortDate(dateValue: string): string {
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
  }).format(new Date(`${dateValue}T00:00:00`))
}

function clampPercent(value: number): number {
  if (!Number.isFinite(value)) return 0
  return Math.min(100, Math.max(0, value))
}

function formatOneDecimalPercent(value: number): string {
  if (!Number.isFinite(value)) return '0.0%'
  return `${Math.abs(value).toFixed(1)}%`
}

function getPaceStatusLabel(pace: BudgetPlanPace): string {
  if (pace.status === 'past') return 'Period complete'
  if (pace.status === 'future') return 'Planned month'
  if (pace.status === 'no_budget') return 'No budget set'
  if (pace.status === 'on_pace') return 'On pace'
  return 'On pace'
}

function getPaceDeltaLabel(pace: BudgetPlanPace): string | null {
  if (pace.status === 'reserve') return `${formatOneDecimalPercent(pace.delta_pct)} under pace`
  if (pace.status === 'deficit') return `${formatOneDecimalPercent(pace.delta_pct)} over pace`
  return null
}

function getPaceOutcomeLabel(pace: BudgetPlanPace): string | null {
  if (pace.status === 'past' || pace.status === 'future' || pace.status === 'no_budget') {
    return null
  }
  if (pace.eta_status === 'runs_out_before_month_end' && pace.eta_date) {
    return `Runs out around ${formatShortDate(pace.eta_date)}`
  }
  if (pace.eta_status === 'already_over_budget') return 'Already over budget'
  if (pace.eta_status === 'available_after_first_elapsed_day') {
    return 'ETA pending'
  }
  return 'Lasts through month end'
}

const PACE_MONEY_OPTS = { minimumFractionDigits: 2 } as const

function PacePositionValue({
  pace,
  currency,
}: {
  pace: BudgetPlanPace
  currency: string
}) {
  if (pace.status === 'reserve') {
    return (
      <span className="inline-flex flex-wrap items-baseline gap-x-1">
        <MoneyParts amount={pace.reserve_amount} currency={currency} options={PACE_MONEY_OPTS} />
        <span>reserve</span>
      </span>
    )
  }
  if (pace.status === 'deficit') {
    return (
      <span className="inline-flex flex-wrap items-baseline gap-x-1">
        <MoneyParts amount={pace.deficit_amount} currency={currency} options={PACE_MONEY_OPTS} />
        <span>deficit</span>
      </span>
    )
  }
  return <>{getPaceStatusLabel(pace)}</>
}

function paceTickFillColor(filledIndex: number, filledCount: number): string {
  if (filledCount <= 0) return PACE_TICK_EMPTY_FILL
  const t = filledIndex / Math.max(filledCount - 1, 1)
  if (t < 0.35) return '#5a9a88'
  if (t < 0.7) return '#6dad95'
  return '#77bba6'
}

function tickIndexForRatio(ratio: number, tickCount: number): number {
  return Math.min(tickCount - 1, Math.max(0, Math.round(ratio * tickCount) - 1))
}

function tickCenterLeftPx(tickIndex: number): number {
  return tickIndex * (PACE_TICK_WIDTH + PACE_TICK_GAP) + PACE_TICK_WIDTH / 2
}

export function paceStripMarkersShouldMerge(
  paceMarkerTick: number | null,
  projectedMarkerTick: number | null,
  minimumDistance = 12
): boolean {
  if (paceMarkerTick == null || projectedMarkerTick == null) return false
  return (
    Math.abs(tickCenterLeftPx(paceMarkerTick) - tickCenterLeftPx(projectedMarkerTick)) <
    minimumDistance
  )
}

function PaceStripMarkerHotspot({
  tickIndex,
  label,
  description,
  rulerLeft,
}: {
  tickIndex: number
  label: string
  description: ReactNode
  rulerLeft?: number
}) {
  return (
    <div
      className={cn(
        'absolute z-10 -translate-x-1/2',
        rulerLeft == null ? 'top-1/2 -translate-y-1/2' : 'bottom-0'
      )}
      style={{ left: rulerLeft == null ? tickCenterLeftPx(tickIndex) : rulerLeft }}
    >
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label={label}
            className={cn(
              'w-3 cursor-help rounded-sm border-0 bg-transparent p-0 outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
              rulerLeft == null ? 'h-4' : 'h-[21px]'
            )}
          />
        </TooltipTrigger>
        <TooltipContent side="top" className="leading-relaxed whitespace-normal">
          {description}
        </TooltipContent>
      </Tooltip>
    </div>
  )
}

function MarkerAmountTooltipLine({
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
        <MoneyParts amount={amount} currency={currency} options={PACE_MONEY_OPTS} />
      </span>
      {suffix ? <span className="text-muted-foreground">{suffix}</span> : null}
    </span>
  )
}

export function BudgetPaceTickStrip({
  ratio,
  paceMarkerRatio,
  projectedMarkerRatio,
  paceMarkerAmount,
  projectedMarkerAmount,
  currency,
  criticalRisk = false,
  className,
  progressbarLabel,
  appearance = 'compact',
  health,
}: {
  ratio: number
  paceMarkerRatio?: number
  /** Month-end projected spend / budget. The ruler expands to include this value. */
  projectedMarkerRatio?: number | null
  paceMarkerAmount?: number | null
  projectedMarkerAmount?: number | null
  currency?: string
  criticalRisk?: boolean
  className?: string
  progressbarLabel?: string
  appearance?: 'compact' | 'ruler'
  health?: BudgetHealth
}) {
  const stripRef = useRef<HTMLDivElement | null>(null)
  const rulerGeometry = useBudgetPaceRulerGeometry(
    stripRef,
    appearance === 'ruler',
    ratio,
    projectedMarkerRatio
  )
  const [tickCount, setTickCount] = useState(PACE_TICK_FALLBACK_COUNT)
  const tickIndices = useMemo(
    () => Array.from({ length: tickCount }, (_, tick) => tick),
    [tickCount]
  )
  const actual = Number.isFinite(ratio) ? Math.max(0, ratio) : 0
  const ratioLimit = appearance === 'ruler' ? rulerGeometry.maxRatio : 1
  const r = Math.min(ratioLimit, actual)
  const marker =
    paceMarkerRatio != null && Number.isFinite(paceMarkerRatio)
      ? Math.min(ratioLimit, Math.max(0, paceMarkerRatio))
      : null
  const projectedOverBudget =
    projectedMarkerRatio != null &&
    Number.isFinite(projectedMarkerRatio) &&
    projectedMarkerRatio > 1
  const projected =
    projectedMarkerRatio != null && Number.isFinite(projectedMarkerRatio)
      ? Math.min(ratioLimit, Math.max(0, projectedMarkerRatio))
      : null
  const filled = Math.round(Math.min(1, r) * tickCount)
  const markerIdx = marker == null ? null : tickIndexForRatio(marker, tickCount)
  const projectedIdx =
    projected == null
      ? null
      : projectedOverBudget
        ? tickCount - 1
        : tickIndexForRatio(projected, tickCount)
  const paceLeft = rulerGeometry.markerCenter(marker)
  const projectedLeft = rulerGeometry.markerCenter(projected)
  const markersOverlap =
    appearance === 'ruler'
      ? paceLeft != null && projectedLeft != null && Math.abs(paceLeft - projectedLeft) < 12
      : paceStripMarkersShouldMerge(markerIdx, projectedIdx)
  const paceMarkerLabel =
    marker == null ? '' : `, pace marker at ${(marker * 100).toFixed(0)} percent`
  const projectedMarkerLabel =
    projected == null
      ? ''
      : projectedOverBudget && appearance !== 'ruler'
        ? ', projected over budget marker at end'
        : `, projected marker at ${(projected * 100).toFixed(0)} percent`
  const showPaceTooltip =
    markerIdx != null &&
    paceMarkerAmount != null &&
    Number.isFinite(paceMarkerAmount) &&
    Boolean(currency)
  const showProjectedTooltip =
    projectedIdx != null &&
    projectedMarkerAmount != null &&
    Number.isFinite(projectedMarkerAmount) &&
    Boolean(currency)
  const paceAriaLabel = showPaceTooltip
    ? `Expected pace ${moneyDisplayString(paceMarkerAmount, currency, PACE_MONEY_OPTS)}`
    : null
  const projectedAriaLabel = showProjectedTooltip
    ? projectedOverBudget
      ? `Projected ${moneyDisplayString(projectedMarkerAmount, currency, PACE_MONEY_OPTS)} over budget`
      : `Projected ${moneyDisplayString(projectedMarkerAmount, currency, PACE_MONEY_OPTS)}`
    : null
  const markerCurrency = currency?.trim() ?? ''
  const paceTooltipNode =
    showPaceTooltip && paceMarkerAmount != null && markerCurrency ? (
      <MarkerAmountTooltipLine
        title="Expected pace"
        amount={paceMarkerAmount}
        currency={markerCurrency}
      />
    ) : null
  const projectedTooltipNode =
    showProjectedTooltip && projectedMarkerAmount != null && markerCurrency ? (
      <MarkerAmountTooltipLine
        title="Projected"
        amount={projectedMarkerAmount}
        currency={markerCurrency}
        suffix={projectedOverBudget ? 'over budget' : undefined}
      />
    ) : null

  useEffect(() => {
    const strip = stripRef.current
    if (!strip || appearance === 'ruler') return

    const updateTickCount = () => {
      const width = strip.clientWidth
      const nextTickCount = Math.max(
        1,
        Math.floor((width + PACE_TICK_GAP) / (PACE_TICK_WIDTH + PACE_TICK_GAP))
      )
      setTickCount((current) => (current === nextTickCount ? current : nextTickCount))
    }

    updateTickCount()

    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', updateTickCount)
      return () => window.removeEventListener('resize', updateTickCount)
    }

    const observer = new ResizeObserver(updateTickCount)
    observer.observe(strip)
    return () => observer.disconnect()
  }, [appearance])

  return (
    <figure
      className={cn(
        'relative flex w-full items-center py-0',
        appearance === 'ruler' && 'budget-pace-ruler',
        className
      )}
      role={progressbarLabel ? 'progressbar' : undefined}
      aria-label={
        progressbarLabel ??
        `About ${(r * 100).toFixed(0)} percent${appearance === 'compact' ? `; ${filled} filled segments` : ''}${paceMarkerLabel}${projectedMarkerLabel}`
      }
      aria-valuemin={progressbarLabel ? 0 : undefined}
      aria-valuemax={progressbarLabel ? ratioLimit * 100 : undefined}
      aria-valuenow={progressbarLabel ? r * 100 : undefined}
      aria-valuetext={
        progressbarLabel ? `${(actual * 100).toFixed(1)}% of budget spent` : undefined
      }
      tabIndex={progressbarLabel ? 0 : undefined}
    >
      {appearance === 'ruler' ? (
        <div ref={stripRef} className="w-full">
          <BudgetPaceRuler
            ratio={ratio}
            geometry={rulerGeometry}
            health={health}
            paceRatio={marker}
            projectedRatio={projected}
            projectedOverBudget={projectedOverBudget}
          />
        </div>
      ) : (
        <div
          ref={stripRef}
          className="flex w-full items-end overflow-hidden"
          style={{ gap: PACE_TICK_GAP }}
          aria-hidden="true"
        >
          {tickIndices.map((tick) => {
            const isProjectedMarker = projectedIdx === tick
            const isPaceMarker = markerIdx === tick
            const isCriticalOverPace =
              criticalRisk && markerIdx != null && tick > markerIdx && tick < filled
            return (
              <span
                key={`budget-pace-tick-${tick}`}
                className="block shrink-0 rounded-full"
                style={{
                  height: PACE_TICK_HEIGHT,
                  width: PACE_TICK_WIDTH,
                  backgroundColor: isProjectedMarker
                    ? projectedOverBudget
                      ? PACE_TICK_CRITICAL_FILL
                      : PACE_TICK_PROJECTED_FILL
                    : isPaceMarker
                      ? PACE_TICK_MARKER_FILL
                      : isCriticalOverPace
                        ? PACE_TICK_CRITICAL_FILL
                        : tick < filled
                          ? paceTickFillColor(tick, filled)
                          : PACE_TICK_EMPTY_FILL,
                }}
              />
            )
          })}
        </div>
      )}

      {markersOverlap && paceTooltipNode && projectedTooltipNode && markerIdx != null ? (
        <PaceStripMarkerHotspot
          tickIndex={markerIdx}
          rulerLeft={appearance === 'ruler' ? paceLeft : undefined}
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
          {markerIdx != null && paceTooltipNode && paceAriaLabel ? (
            <PaceStripMarkerHotspot
              tickIndex={markerIdx}
              rulerLeft={appearance === 'ruler' ? paceLeft : undefined}
              label={paceAriaLabel}
              description={paceTooltipNode}
            />
          ) : null}
          {projectedIdx != null && projectedTooltipNode && projectedAriaLabel ? (
            <PaceStripMarkerHotspot
              tickIndex={projectedIdx}
              rulerLeft={appearance === 'ruler' ? projectedLeft : undefined}
              label={projectedAriaLabel}
              description={projectedTooltipNode}
            />
          ) : null}
        </>
      )}
    </figure>
  )
}

function getProjectedMarkerRatio(pace: BudgetPlanPace, totalAmount: number): number | null {
  if (
    pace.projected_month_end_amount == null ||
    pace.status === 'past' ||
    pace.status === 'future' ||
    pace.status === 'no_budget' ||
    !(totalAmount > 0)
  ) {
    return null
  }
  return pace.projected_month_end_amount / totalAmount
}

export function MonthlyPaceCard({
  plan,
  className,
  insight,
}: {
  plan: BudgetPlanResponse
  className?: string
  insight?: ReactNode
}) {
  const pace = plan.pace
  const actualPct = Number.isFinite(pace.actual_pct) ? Math.max(0, pace.actual_pct) : 0
  const expectedPct = clampPercent(pace.expected_pct)
  const deltaLabel = getPaceDeltaLabel(pace)
  const criticalRisk = isBudgetCritical(pace.health)
  const projectedMarkerRatio = getProjectedMarkerRatio(pace, plan.total_amount)
  const overBudgetAmount = plan.total_amount > 0 ? Math.max(0, plan.spent - plan.total_amount) : 0

  return (
    <section
      data-slot="budget-monthly-pace"
      className={cn('flex min-w-0 flex-col [font-family:var(--font-family-sans)]', className)}
      aria-labelledby="budgeting-monthly-pace-heading"
    >
      <OverviewSectionTitle
        id="budgeting-monthly-pace-heading"
        className="font-[family-name:inherit]"
      >
        Monthly pace
      </OverviewSectionTitle>
      <MetricCard
        padding="md"
        data-budget-panel-static
        className={cn(
          'relative w-full',
          insight ? 'z-10 shrink-0' : 'flex-1',
          OVERVIEW_OUTER_CARD_SHADOW_CLASS
        )}
        contentClassName="p-5"
      >
        <div className="flex min-w-0 flex-col">
          <div className="flex min-w-0 flex-wrap items-end gap-x-3 gap-y-1">
            <p
              className={cn(
                'vestry-type-money text-foreground',
                OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME
              )}
            >
              {formatOneDecimalPercent(pace.actual_pct)}
            </p>
            {deltaLabel ? (
              <p
                className={cn(
                  'mb-1 text-sm leading-tight',
                  pace.status === 'reserve' && 'text-emerald-ink',
                  pace.status === 'deficit' && 'text-red-ink'
                )}
              >
                {deltaLabel}
              </p>
            ) : null}
          </div>

          <BudgetPaceTickStrip
            appearance="ruler"
            health={pace.health}
            ratio={actualPct / 100}
            paceMarkerRatio={expectedPct / 100}
            projectedMarkerRatio={projectedMarkerRatio}
            paceMarkerAmount={pace.expected_amount}
            projectedMarkerAmount={pace.projected_month_end_amount}
            currency={plan.currency}
            criticalRisk={criticalRisk}
            className="w-full"
          />

          <div className="mt-3 min-w-0">
            <dl className="budget-progress-legend budget-pace-legend min-w-0 text-muted-foreground">
              {[
                { label: 'Spent', amount: plan.spent, color: getBudgetHealthColor(pace.health) },
                {
                  label: 'Expected',
                  amount: pace.expected_amount,
                  color: 'var(--budget-pace-expected)',
                },
                {
                  label: 'Projected',
                  amount: pace.projected_month_end_amount,
                  color: 'var(--budget-pace-projected)',
                },
                ...(overBudgetAmount > 0
                  ? [
                      {
                        label: 'Over budget',
                        amount: overBudgetAmount,
                        color: 'var(--budget-pace-overrun)',
                      },
                    ]
                  : []),
              ].map(({ label, amount, color }) => (
                <div key={label}>
                  <dt>
                    <span
                      className="budget-progress-key shrink-0"
                      style={{ backgroundColor: color }}
                      aria-hidden="true"
                    />
                    {label}
                  </dt>
                  <dd>
                    {amount == null ? (
                      '—'
                    ) : (
                      <MoneyParts
                        amount={amount}
                        currency={plan.currency}
                        options={PACE_MONEY_OPTS}
                      />
                    )}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        </div>
      </MetricCard>
      {insight}
    </section>
  )
}

function pacePositionClassName(status: BudgetPlanPace['status']): string {
  if (status === 'reserve') return 'text-emerald-ink'
  if (status === 'deficit') return 'text-red-ink'
  return 'text-muted-foreground'
}

function paceTrendArrow(status: BudgetPlanPace['status']): string | null {
  if (status === 'reserve') return '↑'
  if (status === 'deficit') return '↓'
  return null
}

function isInlinePositionStatus(status: BudgetPlanPace['status']): boolean {
  return status === 'reserve' || status === 'deficit'
}

function MonthlyPaceCompactHeadline({
  pace,
  currency,
  deltaLabel,
}: {
  pace: BudgetPlanPace
  currency: string
  deltaLabel: string | null
}) {
  const inlinePosition = isInlinePositionStatus(pace.status)
  const trendArrow = paceTrendArrow(pace.status)
  const positionClassName = pacePositionClassName(pace.status)
  const positionAmount =
    pace.status === 'reserve'
      ? pace.reserve_amount
      : pace.status === 'deficit'
        ? pace.deficit_amount
        : null

  return (
    <div className="flex min-w-0 flex-wrap items-end gap-x-2 gap-y-1">
      <p className="text-[30px] font-light leading-none text-foreground">
        {formatOneDecimalPercent(pace.actual_pct)}
      </p>
      {inlinePosition && positionAmount != null ? (
        <p className={cn('mb-0.5 text-[11px] leading-tight', positionClassName)}>
          <MoneyParts amount={positionAmount} currency={currency} options={PACE_MONEY_OPTS} />
        </p>
      ) : null}
      {deltaLabel ? (
        <p
          className={cn(
            'mb-0.5 inline-flex items-center gap-1 text-[11px] leading-tight',
            positionClassName
          )}
        >
          {trendArrow ? <span aria-hidden>{trendArrow}</span> : null}
          {deltaLabel}
        </p>
      ) : null}
    </div>
  )
}

function MonthlyPaceCompactBottomMeta({
  pace,
  currency,
  outcomeLabel,
  projectedAmount,
}: {
  pace: BudgetPlanPace
  currency: string
  outcomeLabel: string | null
  projectedAmount: number | null
}) {
  const inlinePosition = isInlinePositionStatus(pace.status)
  const showBottomMeta = !inlinePosition || Boolean(outcomeLabel) || projectedAmount != null

  if (!showBottomMeta) return null

  return (
    <div
      className={cn(
        'flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1',
        inlinePosition ? 'justify-end' : 'justify-between'
      )}
    >
      {!inlinePosition ? (
        <span className={cn('tabular-nums', pacePositionClassName(pace.status))}>
          <PacePositionValue pace={pace} currency={currency} />
        </span>
      ) : null}
      {outcomeLabel ? <span className="text-muted-foreground">{outcomeLabel}</span> : null}
      {projectedAmount != null ? (
        <span className="inline-flex flex-wrap items-baseline gap-x-1 text-muted-foreground">
          <span>Projected</span>
          <MoneyParts amount={projectedAmount} currency={currency} options={PACE_MONEY_OPTS} />
          <span>by month end</span>
        </span>
      ) : null}
    </div>
  )
}

/** Empty / no-budget pace card: full geometry, muted body, chat CTA to set a budget. */
export function MonthlyPaceCompactEmptyCard({
  spent = 0,
  currency,
  className,
}: {
  spent?: number
  currency: string
  className?: string
}) {
  return (
    <MetricCard
      as="section"
      padding="md"
      label="Monthly pace"
      labelClassName="vestry-type-small"
      className={cn('relative w-full', className)}
    >
      <div className="flex min-w-0 flex-col">
        <div className="pointer-events-none select-none opacity-[0.38]" aria-hidden>
          <p className="text-[30px] font-light leading-none text-foreground">0.0%</p>
          <BudgetPaceTickStrip ratio={0} className="mt-3 w-full" />
          <p className="mt-3 flex flex-wrap items-baseline gap-x-1.5 gap-y-1 text-[11px] leading-tight text-foreground">
            <span className="tabular-nums">
              <MoneyParts amount={spent} currency={currency} />
            </span>
            <span className="text-subtle">/</span>
            <span className="tabular-nums text-subtle">—</span>
          </p>
        </div>

        <div className="mt-3 flex min-w-0 items-center justify-between gap-3">
          <p className="sr-only">No budget set</p>
          <Link
            to={setMonthlyBudgetChatHref()}
            className="inline-flex min-h-7 items-center gap-1 rounded-md text-[12px] font-medium text-foreground transition-colors hover:text-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
          >
            Set budget in chat
            <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
          </Link>
        </div>
      </div>
    </MetricCard>
  )
}

export function MonthlyPaceCompactCard({
  plan,
  className,
  showForecastMeta = true,
}: {
  plan: BudgetPlanResponse
  className?: string
  showForecastMeta?: boolean
}) {
  const pace = plan.pace
  const isNoBudget = pace.status === 'no_budget' || !(plan.total_amount > 0)

  if (isNoBudget) {
    return (
      <MonthlyPaceCompactEmptyCard
        spent={plan.spent}
        currency={plan.currency}
        className={className}
      />
    )
  }

  const actualPct = clampPercent(pace.actual_pct)
  const expectedPct = clampPercent(pace.expected_pct)
  const deltaLabel = getPaceDeltaLabel(pace)
  const outcomeLabel = showForecastMeta ? getPaceOutcomeLabel(pace) : null
  const projectedAmount =
    showForecastMeta &&
    pace.projected_month_end_amount != null &&
    pace.status !== 'past' &&
    pace.status !== 'future' &&
    pace.status !== 'no_budget'
      ? pace.projected_month_end_amount
      : null
  const criticalRisk = isBudgetCritical(pace.health)

  return (
    <MetricCard
      as="section"
      padding="md"
      label="Monthly pace"
      labelClassName="vestry-type-small"
      className={cn('relative w-full', className)}
    >
      <div className="flex min-w-0 flex-col">
        <MonthlyPaceCompactHeadline pace={pace} currency={plan.currency} deltaLabel={deltaLabel} />

        <BudgetPaceTickStrip
          ratio={actualPct / 100}
          paceMarkerRatio={expectedPct / 100}
          projectedMarkerRatio={
            projectedAmount != null && plan.total_amount > 0
              ? projectedAmount / plan.total_amount
              : null
          }
          paceMarkerAmount={pace.expected_amount}
          projectedMarkerAmount={projectedAmount}
          currency={plan.currency}
          criticalRisk={criticalRisk}
          className="mt-3 w-full"
        />

        <div className="mt-3 flex min-w-0 flex-col gap-1.5 text-[11px] leading-tight">
          <p className="flex flex-wrap items-baseline gap-x-1.5 gap-y-1 text-foreground">
            <MoneyParts amount={plan.spent} currency={plan.currency} options={PACE_MONEY_OPTS} />
            <span className="text-subtle">/</span>
            <span className="text-subtle">
              <MoneyParts
                amount={plan.total_amount}
                currency={plan.currency}
                options={PACE_MONEY_OPTS}
              />
            </span>
          </p>

          <MonthlyPaceCompactBottomMeta
            pace={pace}
            currency={plan.currency}
            outcomeLabel={outcomeLabel}
            projectedAmount={projectedAmount}
          />
        </div>
      </div>
    </MetricCard>
  )
}
