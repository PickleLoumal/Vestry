import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { cn } from '@/lib/utils'
import type { BudgetPlanPace, BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { ArrowRight01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

/** Prefill for `/chat?new=1&prefill=` when the user starts budget setup from Overview. */
export const SET_MONTHLY_BUDGET_CHAT_PREFILL =
  'Help me set a monthly budget for this month. Review my recent spending and propose a realistic total budget with category allocations I can approve.'

export function setMonthlyBudgetChatHref(): string {
  return `/chat?new=1&prefill=${encodeURIComponent(SET_MONTHLY_BUDGET_CHAT_PREFILL)}`
}

const PACE_TICK_FALLBACK_COUNT = 240
const PACE_TICK_EMPTY_FILL = 'rgba(228, 228, 231, 0.7)'
const PACE_TICK_MARKER_FILL = '#f2b705'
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

function getPaceStatusLabel(pace: BudgetPlanPace, currency: string): string {
  if (pace.status === 'reserve') {
    return `${moneyDisplayString(pace.reserve_amount, currency, { minimumFractionDigits: 2 })} reserve`
  }
  if (pace.status === 'deficit') {
    return `${moneyDisplayString(pace.deficit_amount, currency, { minimumFractionDigits: 2 })} deficit`
  }
  if (pace.status === 'past') return 'Period complete'
  if (pace.status === 'future') return 'Planned month'
  if (pace.status === 'no_budget') return 'No budget set'
  return 'On pace'
}

function getPacePositionAmountLabel(pace: BudgetPlanPace, currency: string): string {
  if (pace.status === 'reserve') {
    return moneyDisplayString(pace.reserve_amount, currency, { minimumFractionDigits: 2 })
  }
  if (pace.status === 'deficit') {
    return moneyDisplayString(pace.deficit_amount, currency, { minimumFractionDigits: 2 })
  }
  return getPaceStatusLabel(pace, currency)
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

function getPaceRunOutRiskPct(pace: BudgetPlanPace): number {
  return pace.historical_risk_pct ?? 0
}

function getPaceRiskBandLabel(pace: BudgetPlanPace): string | null {
  if (!pace.historical_risk_band || pace.historical_risk_pct == null) return null
  const labels: Record<string, string> = {
    low: 'Low risk',
    watch: 'Watch risk',
    high: 'High risk',
    critical: 'Critical risk',
  }
  return labels[pace.historical_risk_band] ?? null
}

function getPaceProjectionLabel(pace: BudgetPlanPace, currency: string): string | null {
  if (pace.projected_month_end_amount == null) return null
  if (pace.status === 'past' || pace.status === 'future' || pace.status === 'no_budget') return null
  const amount = moneyDisplayString(pace.projected_month_end_amount, currency, {
    minimumFractionDigits: 2,
  })
  return `Projected ${amount} by month end`
}

function getPaceProjectionRangeLabel(pace: BudgetPlanPace, currency: string): string | null {
  if (
    pace.historical_projected_p25_amount == null ||
    pace.historical_projected_p75_amount == null
  ) {
    return null
  }
  const lower = moneyDisplayString(pace.historical_projected_p25_amount, currency, {
    minimumFractionDigits: 2,
  })
  const upper = moneyDisplayString(pace.historical_projected_p75_amount, currency, {
    minimumFractionDigits: 2,
  })
  return `Likely range ${lower}–${upper}`
}

function getPaceHeadroomLabel(
  pace: BudgetPlanPace,
  currency: string,
  dailyBudgetAmount: number
): string | null {
  if (pace.status === 'past' || pace.status === 'future' || pace.status === 'no_budget') return null
  const daily = `${moneyDisplayString(dailyBudgetAmount, currency, {
    minimumFractionDigits: 2,
  })}/day available`
  if (pace.headroom_ratio == null) return daily
  const ratio = `${pace.headroom_ratio.toFixed(2)}×`
  return `${daily} · ${ratio} ${pace.headroom_ratio >= 1 ? 'headroom' : 'coverage'}`
}

function paceTickFillColor(filledIndex: number, filledCount: number): string {
  if (filledCount <= 0) return PACE_TICK_EMPTY_FILL
  const t = filledIndex / Math.max(filledCount - 1, 1)
  if (t < 0.35) return '#5a9a88'
  if (t < 0.7) return '#6dad95'
  return '#77bba6'
}

export function BudgetPaceTickStrip({
  ratio,
  paceMarkerRatio,
  criticalRisk = false,
  className,
}: {
  ratio: number
  paceMarkerRatio?: number
  criticalRisk?: boolean
  className?: string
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
  const filled = Math.round(r * tickCount)
  const markerIdx =
    marker == null ? null : Math.min(tickCount - 1, Math.max(0, Math.round(marker * tickCount) - 1))
  const paceMarkerLabel =
    marker == null ? '' : `, pace marker at ${(marker * 100).toFixed(0)} percent`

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
    <div
      className={cn('flex w-full items-center py-0', className)}
      role="img"
      aria-label={`About ${(r * 100).toFixed(0)} percent; ${filled} filled segments${paceMarkerLabel}`}
    >
      <div
        ref={stripRef}
        className="flex w-full items-end overflow-hidden"
        style={{ gap: PACE_TICK_GAP }}
        aria-hidden="true"
      >
        {tickIndices.map((tick) => {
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
                backgroundColor: isPaceMarker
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
    </div>
  )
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
  const statusLabel = getPaceStatusLabel(pace, plan.currency)
  const deltaLabel = getPaceDeltaLabel(pace)
  const outcomeLabel = getPaceOutcomeLabel(pace)
  const criticalRisk = pace.historical_risk_band === 'critical'
  const runOutRiskPct = getPaceRunOutRiskPct(pace)
  const riskLabel =
    pace.historical_risk_pct == null
      ? null
      : `${formatOneDecimalPercent(runOutRiskPct)} run-out risk`
  const riskBandLabel = getPaceRiskBandLabel(pace)
  const projectionLabel = getPaceProjectionLabel(pace, plan.currency)
  const projectionRangeLabel = getPaceProjectionRangeLabel(pace, plan.currency)
  const headroomLabel = getPaceHeadroomLabel(pace, plan.currency, plan.daily_budget_amount)
  return (
    <MetricCard
      label="Monthly pace"
      className={cn('relative w-full', className)}
      contentClassName="p-5"
    >
      <div className="flex min-w-0 flex-col">
        <div className="flex min-w-0 flex-wrap items-end gap-x-3 gap-y-1">
          <p className="text-5xl leading-none text-zinc-950">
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
          criticalRisk={criticalRisk}
          className="mt-5 w-full"
        />

        <div className="mt-4 flex min-w-0 flex-col gap-2 sm:flex-row sm:items-start sm:justify-between sm:gap-6">
          <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm text-zinc-900">
            <span className="tabular-nums">
              <MoneyParts amount={plan.spent} currency={plan.currency} />
            </span>
            <span className="text-zinc-400">/</span>
            <span className="tabular-nums text-zinc-400">
              <MoneyParts amount={plan.total_amount} currency={plan.currency} />
            </span>
            <span className="text-zinc-400">budget</span>
          </p>

          <div className="flex min-w-0 flex-col gap-1.5 text-sm leading-tight sm:items-end sm:text-right">
            <p
              className={cn(
                'text-pretty',
                pace.status === 'reserve' && 'text-emerald-700',
                pace.status === 'deficit' && 'text-red-600',
                pace.status !== 'reserve' && pace.status !== 'deficit' && 'text-zinc-500'
              )}
            >
              {statusLabel}
            </p>
            {outcomeLabel ? <p className="text-zinc-500">{outcomeLabel}</p> : null}
            {projectionLabel ? <p className="text-zinc-500">{projectionLabel}</p> : null}
            {projectionRangeLabel ? <p className="text-zinc-500">{projectionRangeLabel}</p> : null}
            {headroomLabel ? <p className="text-zinc-500">{headroomLabel}</p> : null}
            {riskLabel ? <p className="text-zinc-500">{riskLabel}</p> : null}
            {riskBandLabel ? <p className="text-zinc-500">{riskBandLabel}</p> : null}
          </div>
        </div>
      </div>
    </MetricCard>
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
  positionLabel,
  deltaLabel,
}: {
  pace: BudgetPlanPace
  positionLabel: string
  deltaLabel: string | null
}) {
  const inlinePosition = isInlinePositionStatus(pace.status)
  const trendArrow = paceTrendArrow(pace.status)
  const positionClassName = pacePositionClassName(pace.status)

  return (
    <div className="flex min-w-0 flex-wrap items-end gap-x-2 gap-y-1">
      <p className="text-[30px] font-light leading-none text-zinc-950">
        {formatOneDecimalPercent(pace.actual_pct)}
      </p>
      {inlinePosition ? (
        <p className={cn('mb-0.5 text-[11px] leading-tight', positionClassName)}>{positionLabel}</p>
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
  statusLabel,
  outcomeLabel,
  projectionLabel,
}: {
  pace: BudgetPlanPace
  statusLabel: string
  outcomeLabel: string | null
  projectionLabel: string | null
}) {
  const inlinePosition = isInlinePositionStatus(pace.status)
  const showBottomMeta = !inlinePosition || Boolean(outcomeLabel) || Boolean(projectionLabel)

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
          {statusLabel}
        </span>
      ) : null}
      {outcomeLabel ? <span className="text-zinc-500">{outcomeLabel}</span> : null}
      {projectionLabel ? <span className="text-zinc-500">{projectionLabel}</span> : null}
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
      label="Monthly pace"
      labelClassName="vestry-type-small"
      className={cn('relative w-full', className)}
      headerClassName="px-4"
      contentClassName="px-4 pb-4 pt-2"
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
  const statusLabel = getPaceStatusLabel(pace, plan.currency)
  const positionLabel = getPacePositionAmountLabel(pace, plan.currency)
  const outcomeLabel = showForecastMeta ? getPaceOutcomeLabel(pace) : null
  const projectionLabel = showForecastMeta ? getPaceProjectionLabel(pace, plan.currency) : null
  const criticalRisk = pace.historical_risk_band === 'critical'

  return (
    <MetricCard
      as="section"
      label="Monthly pace"
      labelClassName="vestry-type-small"
      className={cn('relative w-full', className)}
      headerClassName="px-4"
      contentClassName="px-4 pb-4 pt-2"
    >
      <div className="flex min-w-0 flex-col">
        <MonthlyPaceCompactHeadline
          pace={pace}
          positionLabel={positionLabel}
          deltaLabel={deltaLabel}
        />

        <BudgetPaceTickStrip
          ratio={actualPct / 100}
          paceMarkerRatio={expectedPct / 100}
          criticalRisk={criticalRisk}
          className="mt-3 w-full"
        />

        <div className="mt-3 flex min-w-0 flex-col gap-1.5 text-[11px] leading-tight">
          <p className="flex flex-wrap items-baseline gap-x-1.5 gap-y-1 text-zinc-900">
            <span className="tabular-nums">
              <MoneyParts amount={plan.spent} currency={plan.currency} />
            </span>
            <span className="text-zinc-400">/</span>
            <span className="tabular-nums text-zinc-400">
              <MoneyParts amount={plan.total_amount} currency={plan.currency} />
            </span>
            <span className="text-zinc-400">budget</span>
          </p>

          <MonthlyPaceCompactBottomMeta
            pace={pace}
            statusLabel={statusLabel}
            outcomeLabel={outcomeLabel}
            projectionLabel={projectionLabel}
          />
        </div>
      </div>
    </MetricCard>
  )
}
