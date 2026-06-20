import { Card, CardContent } from '@/components/ui/Card'
import { cn, formatCurrency } from '@/lib/utils'
import type { BudgetPlanPace, BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { useEffect, useMemo, useRef, useState } from 'react'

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

function formatWholePercent(value: number): string {
  if (!Number.isFinite(value)) return '0%'
  return `${Math.round(Math.abs(value))}%`
}

function formatOneDecimalPercent(value: number): string {
  if (!Number.isFinite(value)) return '0.0%'
  return `${Math.abs(value).toFixed(1)}%`
}

function getPaceStatusLabel(pace: BudgetPlanPace): string {
  if (pace.status === 'reserve') {
    return `${formatCurrency(pace.reserve_amount, 'HKD', { minimumFractionDigits: 2 })} reserve · ${formatOneDecimalPercent(pace.delta_pct)} under pace`
  }
  if (pace.status === 'deficit') {
    return `${formatCurrency(pace.deficit_amount, 'HKD', { minimumFractionDigits: 2 })} deficit · ${formatOneDecimalPercent(pace.delta_pct)} over pace`
  }
  if (pace.status === 'past') return 'Period complete'
  if (pace.status === 'future') return 'Planned month'
  if (pace.status === 'no_budget') return 'No budget set'
  return 'On pace'
}

function getPaceResetLabel(plan: BudgetPlanResponse): string | null {
  const pace = plan.pace
  if (pace.status === 'past' || pace.status === 'future' || pace.status === 'no_budget') {
    return null
  }
  return `Resets in ${plan.remaining_day_count}d`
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
  return 'Lasts until reset'
}

function getPaceRunOutRiskPct(pace: BudgetPlanPace): number {
  return pace.historical_risk_pct ?? 0
}

function getPaceRiskBandLabel(pace: BudgetPlanPace): string | null {
  if (!pace.historical_risk_band || pace.historical_risk_pct == null) return null
  const labels: Record<string, string> = {
    low: 'Low risk',
    moderate: 'Moderate risk',
    high: 'High risk',
    critical: 'Critical risk',
  }
  return labels[pace.historical_risk_band] ?? null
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
}: {
  ratio: number
  paceMarkerRatio?: number
  criticalRisk?: boolean
}) {
  const stripRef = useRef<HTMLDivElement | null>(null)
  const [tickCount, setTickCount] = useState(PACE_TICK_FALLBACK_COUNT)
  const tickIndices = useMemo(() => Array.from({ length: tickCount }, (_, tick) => tick), [tickCount])
  const r = Number.isFinite(ratio) ? Math.min(1, Math.max(0, ratio)) : 0
  const marker =
    paceMarkerRatio != null && Number.isFinite(paceMarkerRatio)
      ? Math.min(1, Math.max(0, paceMarkerRatio))
      : null
  const filled = Math.round(r * tickCount)
  const markerIdx =
    marker == null
      ? null
      : Math.min(tickCount - 1, Math.max(0, Math.round(marker * tickCount) - 1))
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
      className="flex w-full items-center py-0"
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
  const statusLabel = getPaceStatusLabel(pace)
  const resetLabel = getPaceResetLabel(plan)
  const outcomeLabel = getPaceOutcomeLabel(pace)
  const criticalRisk = pace.historical_risk_band === 'critical'
  const runOutRiskPct = getPaceRunOutRiskPct(pace)
  const riskLabel =
    pace.historical_risk_pct == null ? null : `${formatOneDecimalPercent(runOutRiskPct)} run-out risk`
  const riskBandLabel = getPaceRiskBandLabel(pace)

  return (
    <Card
      className={cn(
        'relative rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]',
        className
      )}
    >
      <div className="flex flex-col">
        <div className="flex h-[29px] items-center justify-between gap-3 px-1 pb-0 pt-0">
          <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">
            Monthly pace
          </span>
        </div>
        <Card className="relative overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.025),0_5px_14px_rgba(0,0,0,0.03)] ring-1 ring-black/[0.02]">
          <CardContent className="flex flex-col gap-5 p-4">
            <BudgetPaceTickStrip
              ratio={actualPct / 100}
              paceMarkerRatio={expectedPct / 100}
              criticalRisk={criticalRisk}
            />

            <div className="grid gap-x-6 gap-y-2 sm:grid-cols-[minmax(0,1fr)_auto]">
              <p className="text-sm font-medium leading-tight tabular-nums text-zinc-900">
                {formatWholePercent(pace.actual_pct)} used
              </p>
              {resetLabel ? (
                <p className="text-sm font-normal leading-tight tabular-nums text-zinc-500 sm:text-right">
                  {resetLabel}
                </p>
              ) : null}
              <p className="text-sm font-normal leading-tight tabular-nums text-zinc-500">
                {statusLabel}
              </p>
              {outcomeLabel ? (
                <p className="text-sm font-normal leading-tight tabular-nums text-zinc-500 sm:text-right">
                  {outcomeLabel}
                </p>
              ) : null}
              {riskLabel ? (
                <p className="text-sm font-normal leading-tight tabular-nums text-zinc-500 sm:text-right">
                  {riskLabel}
                </p>
              ) : null}
              {riskBandLabel ? (
                <p className="text-sm font-normal leading-tight text-zinc-500">{riskBandLabel}</p>
              ) : null}
            </div>
          </CardContent>
        </Card>
      </div>
    </Card>
  )
}
