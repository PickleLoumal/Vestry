import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { BudgetPlanPace, BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { ArrowRight01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'

/** Prefill for `/chat?new=1&prefill=` when the user starts budget setup from Overview. */
export const SET_MONTHLY_BUDGET_CHAT_PREFILL =
  'Help me set a monthly budget for this month. Review my recent spending and propose a realistic total budget with category allocations I can approve.'

export function setMonthlyBudgetChatHref(): string {
  return `/chat?new=1&prefill=${encodeURIComponent(SET_MONTHLY_BUDGET_CHAT_PREFILL)}`
}

const PACE_TICK_FALLBACK_COUNT = 240
const PACE_TICK_EMPTY_FILL = 'rgba(228, 228, 231, 0.7)'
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

function PaceMetaStat({
  label,
  value,
  hint,
  className,
  valueClassName,
}: {
  label: string
  value: ReactNode
  hint?: ReactNode
  className?: string
  valueClassName?: string
}) {
  return (
    <div className={cn('min-w-0 w-full', className)}>
      <p className="text-[11px] leading-none text-zinc-400">{label}</p>
      <div
        className={cn(
          'mt-1.5 min-w-0 text-sm leading-snug break-words tabular-nums text-zinc-900',
          valueClassName
        )}
      >
        {value}
      </div>
      {hint ? (
        <div className="mt-1 min-w-0 text-[11px] leading-snug break-words text-zinc-500">
          {hint}
        </div>
      ) : null}
    </div>
  )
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
}: {
  tickIndex: number
  label: string
  description: ReactNode
}) {
  return (
    <div
      className="absolute top-1/2 z-10 -translate-x-1/2 -translate-y-1/2"
      style={{ left: tickCenterLeftPx(tickIndex) }}
    >
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label={label}
            className="h-4 w-3 cursor-help rounded-sm border-0 bg-transparent p-0 outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
          />
        </TooltipTrigger>
        <TooltipContent
          side="top"
          className="rounded-lg border border-zinc-200/80 bg-white px-2.5 py-1.5 text-[12px] font-normal leading-relaxed whitespace-normal text-zinc-700 shadow-[0_6px_18px_-10px_rgba(0,0,0,0.24),0_1px_5px_-3px_rgba(0,0,0,0.16)]"
        >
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
      <span className="tabular-nums text-zinc-900">
        <MoneyParts amount={amount} currency={currency} options={PACE_MONEY_OPTS} />
      </span>
      {suffix ? <span className="text-zinc-500">{suffix}</span> : null}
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
}: {
  ratio: number
  paceMarkerRatio?: number
  /** Month-end projected spend / budget. Values above 1 mark the end tick in red. */
  projectedMarkerRatio?: number | null
  paceMarkerAmount?: number | null
  projectedMarkerAmount?: number | null
  currency?: string
  criticalRisk?: boolean
  className?: string
  progressbarLabel?: string
}) {
  const stripRef = useRef<HTMLDivElement | null>(null)
  const [tickCount, setTickCount] = useState(PACE_TICK_FALLBACK_COUNT)
  const tickIndices = useMemo(
    () => Array.from({ length: tickCount }, (_, tick) => tick),
    [tickCount]
  )
  const r = Number.isFinite(ratio) ? Math.min(1, Math.max(0, ratio)) : 0
  const marker =
    paceMarkerRatio != null && Number.isFinite(paceMarkerRatio)
      ? Math.min(1, Math.max(0, paceMarkerRatio))
      : null
  const projectedOverBudget =
    projectedMarkerRatio != null &&
    Number.isFinite(projectedMarkerRatio) &&
    projectedMarkerRatio > 1
  const projected =
    projectedMarkerRatio != null && Number.isFinite(projectedMarkerRatio)
      ? Math.min(1, Math.max(0, projectedMarkerRatio))
      : null
  const filled = Math.round(r * tickCount)
  const markerIdx = marker == null ? null : tickIndexForRatio(marker, tickCount)
  const projectedIdx =
    projected == null
      ? null
      : projectedOverBudget
        ? tickCount - 1
        : tickIndexForRatio(projected, tickCount)
  const markersOverlap = paceStripMarkersShouldMerge(markerIdx, projectedIdx)
  const paceMarkerLabel =
    marker == null ? '' : `, pace marker at ${(marker * 100).toFixed(0)} percent`
  const projectedMarkerLabel =
    projected == null
      ? ''
      : projectedOverBudget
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
    if (!strip) return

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
  }, [])

  return (
    <figure
      className={cn('relative flex w-full items-center py-0', className)}
      role={progressbarLabel ? 'progressbar' : undefined}
      aria-label={
        progressbarLabel ??
        `About ${(r * 100).toFixed(0)} percent; ${filled} filled segments${paceMarkerLabel}${projectedMarkerLabel}`
      }
      aria-valuemin={progressbarLabel ? 0 : undefined}
      aria-valuemax={progressbarLabel ? 100 : undefined}
      aria-valuenow={progressbarLabel ? Math.round(r * 100) : undefined}
      tabIndex={progressbarLabel ? 0 : undefined}
    >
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

      {markersOverlap && paceTooltipNode && projectedTooltipNode && markerIdx != null ? (
        <PaceStripMarkerHotspot
          tickIndex={markerIdx}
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
              label={paceAriaLabel}
              description={paceTooltipNode}
            />
          ) : null}
          {projectedIdx != null && projectedTooltipNode && projectedAriaLabel ? (
            <PaceStripMarkerHotspot
              tickIndex={projectedIdx}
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
}: {
  plan: BudgetPlanResponse
  className?: string
}) {
  const pace = plan.pace
  const actualPct = clampPercent(pace.actual_pct)
  const expectedPct = clampPercent(pace.expected_pct)
  const deltaLabel = getPaceDeltaLabel(pace)
  const outcomeLabel = getPaceOutcomeLabel(pace)
  const criticalRisk = pace.historical_risk_band === 'critical'
  const projectedMarkerRatio = getProjectedMarkerRatio(pace, plan.total_amount)

  return (
    <section className={cn('min-w-0', className)} aria-labelledby="budgeting-monthly-pace-heading">
      <OverviewSectionTitle id="budgeting-monthly-pace-heading">Monthly pace</OverviewSectionTitle>
      <MetricCard
        padding="md"
        className={cn('relative w-full', OVERVIEW_OUTER_CARD_SHADOW_CLASS)}
        contentClassName="p-5"
      >
        <div className="flex min-w-0 flex-col">
          <div className="flex min-w-0 flex-wrap items-end gap-x-3 gap-y-1">
            <p className="text-3xl leading-none text-zinc-950">
              {formatOneDecimalPercent(pace.actual_pct)}
            </p>
            {deltaLabel ? (
              <p
                className={cn(
                  'mb-1 text-sm leading-tight',
                  pace.status === 'reserve' && 'text-emerald-700',
                  pace.status === 'deficit' && 'text-red-600'
                )}
              >
                {deltaLabel}
              </p>
            ) : null}
          </div>

          <BudgetPaceTickStrip
            ratio={actualPct / 100}
            paceMarkerRatio={expectedPct / 100}
            projectedMarkerRatio={projectedMarkerRatio}
            paceMarkerAmount={pace.expected_amount}
            projectedMarkerAmount={pace.projected_month_end_amount}
            currency={plan.currency}
            criticalRisk={criticalRisk}
            className="mt-5 w-full"
          />

          <div className="mt-5 flex w-full min-w-0 flex-col gap-4 sm:flex-row sm:items-start sm:justify-between sm:gap-5">
            <PaceMetaStat
              className="sm:w-auto"
              label="Spent"
              value={
                <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                  <MoneyParts
                    amount={plan.spent}
                    currency={plan.currency}
                    options={PACE_MONEY_OPTS}
                  />
                  <span className="text-zinc-400">/</span>
                  <span className="text-zinc-400">
                    <MoneyParts
                      amount={plan.total_amount}
                      currency={plan.currency}
                      options={PACE_MONEY_OPTS}
                    />
                  </span>
                  <span className="text-[11px] font-normal text-zinc-400">budget</span>
                </p>
              }
            />
            <PaceMetaStat
              className="sm:w-auto sm:text-right"
              label="Position"
              valueClassName={cn(
                pace.status === 'reserve' && 'text-emerald-700',
                pace.status === 'deficit' && 'text-red-600'
              )}
              value={<PacePositionValue pace={pace} currency={plan.currency} />}
              hint={outcomeLabel}
            />
          </div>
        </div>
      </MetricCard>
    </section>
  )
}

function pacePositionClassName(status: BudgetPlanPace['status']): string {
  if (status === 'reserve') return 'text-emerald-700'
  if (status === 'deficit') return 'text-red-600'
  return 'text-zinc-500'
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
      <p className="text-[30px] font-light leading-none text-zinc-950">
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
      {outcomeLabel ? <span className="text-zinc-500">{outcomeLabel}</span> : null}
      {projectedAmount != null ? (
        <span className="inline-flex flex-wrap items-baseline gap-x-1 text-zinc-500">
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
          <p className="text-[30px] font-light leading-none text-zinc-950">0.0%</p>
          <BudgetPaceTickStrip ratio={0} className="mt-3 w-full" />
          <p className="mt-3 flex flex-wrap items-baseline gap-x-1.5 gap-y-1 text-[11px] leading-tight text-zinc-900">
            <span className="tabular-nums">
              <MoneyParts amount={spent} currency={currency} />
            </span>
            <span className="text-zinc-400">/</span>
            <span className="tabular-nums text-zinc-400">—</span>
            <span className="text-zinc-400">budget</span>
          </p>
        </div>

        <div className="mt-3 flex min-w-0 items-center justify-between gap-3">
          <p className="sr-only">No budget set</p>
          <Link
            to={setMonthlyBudgetChatHref()}
            className="inline-flex min-h-7 items-center gap-1 rounded-md text-[12px] font-medium text-zinc-900 transition-colors hover:text-zinc-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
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
  const criticalRisk = pace.historical_risk_band === 'critical'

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
          <p className="flex flex-wrap items-baseline gap-x-1.5 gap-y-1 text-zinc-900">
            <MoneyParts amount={plan.spent} currency={plan.currency} options={PACE_MONEY_OPTS} />
            <span className="text-zinc-400">/</span>
            <span className="text-zinc-400">
              <MoneyParts
                amount={plan.total_amount}
                currency={plan.currency}
                options={PACE_MONEY_OPTS}
              />
            </span>
            <span className="text-zinc-400">budget</span>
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
