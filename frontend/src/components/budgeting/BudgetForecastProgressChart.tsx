import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import type { BudgetPlanCategoryItem, BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { currencyMinorUnits } from '@/shared/currencyMoney'
import {
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { Curve } from 'recharts'
import { type CategoryForecast, budgetDayDate } from './categoryForecast'
import '@/components/ui/anchored-preview.css'
import './budget-forecast-progress.css'

// Drawing/interaction contract recovered in .codex-analysis/linear-web-20260809:
// BurnUpGraph.di1675t7.js, graphs.B2LrjV7m.js and harness/progress-specimen.js.
// Recharts Curve uses the same d3 curveMonotoneX. All amounts/forecasts come from
// the budget response; only SVG coordinates and daily-bar normalization live here.
const HEIGHT = 200
const TOP = 38
const BOTTOM = 170
const DIAMOND =
  'M7.18245 2.397C7.60792 1.86766 8.39209 1.86767 8.81755 2.39701L12.7533 7.29365C13.0822 7.70282 13.0822 8.29718 12.7533 8.70635L8.81755 13.603C8.39208 14.1323 7.60792 14.1323 7.18245 13.603L3.24666 8.70635C2.91778 8.29718 2.91778 7.70282 3.24666 7.29365L7.18245 2.397Z'

function formatDate(value: string) {
  return new Date(`${value}T00:00:00Z`).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

type ActivePoint = { day: number; marker?: 'today' | 'exhaustion' }
const PERCENTILES = ['P50', 'P75', 'P90'] as const
type Percentile = (typeof PERCENTILES)[number]

/** GraphHelpers' activeTickTooltipDate: one row for a date, two for a milestone. */
function ProgressTooltip({
  x,
  width,
  date,
  marker,
  exhausted,
  amount,
  currency,
  projected,
  referenceLabel,
  observationLabel,
  paymentAmount,
}: {
  x: number
  width: number
  date: string
  marker?: ActivePoint['marker']
  exhausted: boolean
  amount: number | null
  currency: string
  projected: boolean
  referenceLabel: string
  observationLabel: string
  paymentAmount?: number | null
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [offset, setOffset] = useState(0)
  // Content changes alter the floating panel width even when its anchor stays put.
  // biome-ignore lint/correctness/useExhaustiveDependencies: remeasure after tooltip content changes.
  useLayoutEffect(() => {
    const tooltipWidth = ref.current?.getBoundingClientRect().width ?? 0
    // Recovered edge clamping allows the floating panel a 5px overhang.
    setOffset(Math.max(-x - 5, Math.min(width + 5 - x - tooltipWidth, -tooltipWidth / 2)))
  }, [x, width, date, amount, marker, paymentAmount])
  return (
    <div
      ref={ref}
      role="tooltip"
      className="vestry-anchored-preview budget-progress-tooltip"
      style={{ left: x, transform: `translate(${offset}px, -1px)` }}
    >
      {marker === 'exhaustion' && (
        <strong>{exhausted ? `${referenceLabel} reached` : `${referenceLabel} runs out`}</strong>
      )}
      <div className="budget-progress-tooltip-row">
        <span>{marker === 'today' ? observationLabel : formatDate(date)}</span>
        {amount != null && (
          <>
            <span className="budget-progress-tooltip-divider" />
            <span
              className="budget-progress-tooltip-amount"
              aria-label={projected ? 'Projected cumulative spend' : 'Daily spend'}
            >
              <MoneyParts
                amount={amount}
                currency={currency}
                options={{ maximumFractionDigits: currencyMinorUnits(currency) }}
              />
            </span>
          </>
        )}
      </div>
      {paymentAmount != null && paymentAmount > 0 && (
        <div className="budget-progress-tooltip-row" aria-label="Daily payment">
          <span>Payment</span>
          <span className="budget-progress-tooltip-divider" />
          <MoneyParts
            amount={paymentAmount}
            currency={currency}
            options={{ maximumFractionDigits: currencyMinorUnits(currency) }}
          />
        </div>
      )}
    </div>
  )
}

export function BudgetForecastProgressChart({
  plan,
  category,
  forecast,
  summary,
  showTitle = true,
  showPercentiles = true,
  legendPosition = 'top',
  dailyAverage = null,
  referenceLabel = 'Budget',
  progressLabel,
  observationLabel = 'Today',
  gracePeriod,
  maxBarWidth = Number.POSITIVE_INFINITY,
  payments,
  referenceSeries,
  legendAction,
}: {
  plan: Pick<BudgetPlanResponse, 'period_start' | 'period_end' | 'as_of_date' | 'currency'>
  category: Pick<
    BudgetPlanCategoryItem,
    'category_id' | 'category_name' | 'allocated_amount' | 'spent' | 'allocation_stats'
  >
  forecast: Pick<
    CategoryForecast,
    | 'state'
    | 'actual'
    | 'observed'
    | 'projectedSeries'
    | 'days'
    | 'hasBudget'
    | 'exhaustionDay'
    | 'projected'
    | 'exhaustionDate'
    | 'utilization'
    | 'exhausted'
  >
  summary: string
  showTitle?: boolean
  showPercentiles?: boolean
  legendPosition?: 'top' | 'bottom' | 'none' | 'right'
  referenceLabel?: string
  progressLabel?: string
  observationLabel?: string
  gracePeriod?: { startDay: number; endDay: number }
  payments?: { daily: number[]; cumulative: number[] }
  referenceSeries?: { balances: (number | null)[]; closed: boolean }
  legendAction?: ReactNode
  maxBarWidth?: number
  dailyAverage?: number | null
}) {
  const id = useId().replace(/:/g, '')
  const container = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(325)
  const [visiblePercentiles, setVisiblePercentiles] = useState<Percentile[]>([])
  const scope = `${plan.period_start}:${category.category_id}:${plan.as_of_date}`
  const [hover, setHover] = useState<{ scope: string; point: ActivePoint } | null>(null)
  if (hover && hover.scope !== scope) setHover(null)
  const active = hover?.scope === scope ? hover.point : null
  const setActive = (point: ActivePoint | null) => setHover(point ? { scope, point } : null)
  useLayoutEffect(() => {
    const element = container.current
    if (!element) return
    const measure = () => {
      const next = element.getBoundingClientRect().width
      if (next > 0) setWidth(next)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  const available =
    forecast.state !== 'future' &&
    forecast.actual.length > 0 &&
    forecast.actual.length === forecast.observed
  const actual = forecast.actual
  const stats = category.allocation_stats
  const percentiles = [stats?.p50_amount, stats?.p75_amount, stats?.p90_amount].map(
    (amount, index) => ({
      label: PERCENTILES[index],
      amount: amount != null && Number.isFinite(amount) ? amount : null,
    })
  )
  const percentileLines = percentiles.filter(
    (point): point is { label: Percentile; amount: number } =>
      point.amount != null && visiblePercentiles.includes(point.label)
  )
  const projected = !payments && forecast.state === 'current' ? forecast.projectedSeries : []
  const referenceAmounts =
    referenceSeries?.balances.filter((amount): amount is number => amount != null) ?? []
  const domainMin = Math.min(
    0,
    category.allocated_amount,
    ...referenceAmounts,
    ...actual.map((point) => point.cumulative),
    ...projected,
    ...(payments?.cumulative ?? []),
    ...percentileLines.map((point) => point.amount)
  )
  const domainMax = Math.max(
    category.allocated_amount,
    ...referenceAmounts,
    ...actual.map((point) => point.cumulative),
    ...projected,
    ...(payments?.cumulative ?? []),
    ...percentileLines.map((point) => point.amount),
    1
  )
  // Day 1 and the final day sit on the plot edges, matching their date labels.
  const x = (day: number) => (Math.max(0, day - 1) / Math.max(1, forecast.days - 1)) * width
  const y = (amount: number) =>
    BOTTOM - ((amount - domainMin) / (domainMax - domainMin)) * (BOTTOM - TOP)
  const zeroY = y(0)
  const actualPoints = [
    { x: x(0), y: zeroY },
    ...actual.map((point) => ({ x: x(point.day), y: y(point.cumulative) })),
  ]
  const todayDay =
    1 +
    Math.round(
      (Date.parse(`${plan.as_of_date}T00:00:00Z`) - Date.parse(`${plan.period_start}T00:00:00Z`)) /
        86_400_000
    )
  const observedPayments =
    payments?.cumulative.slice(0, Math.max(0, Math.min(todayDay, forecast.days))) ?? []
  const paymentPoints = observedPayments.length
    ? [
        { x: x(0), y: zeroY },
        ...observedPayments.map((amount, i) => ({ x: x(i + 1), y: y(amount) })),
      ]
    : []
  // Carry the latest reference horizontally; this is not a balance forecast.
  const referenceEndAmount = referenceSeries?.closed
    ? category.allocated_amount
    : (referenceSeries?.balances.at(-1) ?? null)
  const referencePoints = referenceSeries
    ? [
        ...(referenceSeries.balances[0] != null
          ? [{ x: x(0), y: y(referenceSeries.balances[0]) }]
          : []),
        ...referenceSeries.balances.map((amount, i) => ({
          x: x(i + 1),
          y: amount == null ? Number.NaN : y(amount),
        })),
        ...(referenceSeries.balances.length && referenceEndAmount != null
          ? [{ x: width, y: y(referenceEndAmount) }]
          : []),
      ]
    : [
        { x: 0, y: y(category.allocated_amount) },
        { x: width, y: y(category.allocated_amount) },
      ]
  const last = actual.at(-1)
  const projectedPoints =
    last && projected.length
      ? [
          { x: x(last.day), y: y(last.cumulative) },
          { x: x(forecast.days), y: y(projected[projected.length - 1]) },
        ]
      : []
  const average = dailyAverage != null && Number.isFinite(dailyAverage) ? dailyAverage : null
  const averageAmount =
    average == null
      ? ''
      : moneyDisplayString(average, plan.currency, {
          maximumFractionDigits: currencyMinorUnits(plan.currency),
        })
  const dailyBars = Array.from(
    { length: Math.max(actual.length, observedPayments.length) },
    (_, index) => ({
      day: index + 1,
      spent: actual[index]?.amount ?? 0,
      payment: index < observedPayments.length ? Math.max(0, payments?.daily[index] ?? 0) : 0,
    })
  )
  const maxDaily = Math.max(
    1,
    Math.abs(average ?? 0),
    ...dailyBars.map((point) => Math.abs(point.spent) + point.payment)
  )
  const dailyHeight = (amount: number) => (Math.abs(amount) / maxDaily) * (BOTTOM - TOP) * 0.3
  // Match Daily spending's 3px column gap and 1px inset on each side.
  const barWidth = Math.max(
    1,
    Math.min(maxBarWidth, (width - 3 * (forecast.days - 1)) / forecast.days - 2)
  )
  const exhaustionDay =
    forecast.hasBudget &&
    forecast.exhaustionDay != null &&
    forecast.exhaustionDay >= 1 &&
    forecast.exhaustionDay <= forecast.days
      ? forecast.exhaustionDay
      : null
  const markers: { day: number; kind: 'today' | 'exhaustion' }[] = [
    ...(forecast.state === 'current' && todayDay >= 1 && todayDay <= forecast.days
      ? [{ day: todayDay, kind: 'today' as const }]
      : []),
    ...(exhaustionDay != null ? [{ day: exhaustionDay, kind: 'exhaustion' as const }] : []),
  ]
  const activeDay = active ? Math.max(1, Math.min(forecast.days, active.day)) : null
  // A day's label must not depend on whether the pointer hit its milestone,
  // its bar, or keyboard focus selected it. Keep exhaustion's explicit label.
  const activeMarker =
    active?.marker ??
    (forecast.state === 'current' && activeDay === todayDay ? 'today' : undefined)
  const activeActual = activeDay == null ? null : actual[activeDay - 1]
  const activeProjected =
    activeDay != null && activeDay > forecast.observed
      ? (projected[activeDay - forecast.observed - 1] ?? null)
      : null
  const values = {
    budget: forecast.hasBudget
      ? referenceSeries && activeDay != null
        ? (referenceSeries.balances[activeDay - 1] ??
          (activeDay > referenceSeries.balances.length
            ? referenceEndAmount
            : null))
        : category.allocated_amount
      : null,
    projected: payments
      ? activeDay == null
        ? (payments.cumulative.at(-1) ?? null)
        : (payments.cumulative[activeDay - 1] ?? null)
      : activeDay == null
        ? forecast.projected
        : activeProjected,
    spent: activeDay == null ? category.spent : (activeActual?.cumulative ?? null),
  }
  const activeX =
    active?.marker === 'exhaustion' && exhaustionDay != null
      ? x(exhaustionDay)
      : x(activeDay ?? forecast.observed)
  const activeDate =
    active?.marker === 'exhaustion' && forecast.exhaustionDate
      ? forecast.exhaustionDate
      : budgetDayDate(plan, activeDay ?? forecast.observed)
  const describeAmount = (amount: number | null) =>
    amount == null ? 'unavailable' : `${amount} ${plan.currency}`
  const accessibleValue = `${formatDate(activeDate)}. ${referenceLabel} ${describeAmount(values.budget)}. Spent ${describeAmount(values.spent)}. ${payments ? 'Payment' : 'Projected'} ${describeAmount(values.projected)}.${payments && activeDay != null && payments.daily[activeDay - 1] ? ` Daily payment ${describeAmount(payments.daily[activeDay - 1])}.` : ''}`

  function movePointer(event: PointerEvent<SVGSVGElement>) {
    const bounds = event.currentTarget.getBoundingClientRect()
    if (bounds.width <= 0) return
    const localX = Math.max(
      0,
      Math.min(width, ((event.clientX - bounds.left) / bounds.width) * width)
    )
    // Match Linear's 8px milestone hit area; prefer the exhausted-budget marker.
    const marker = [...markers].reverse().find((point) => Math.abs(x(point.day) - localX) <= 8)
    setActive(
      marker
        ? { day: Math.ceil(marker.day), marker: marker.kind }
        : {
            day: Math.max(
              1,
              Math.min(
                forecast.days,
                1 + Math.round((localX / width) * Math.max(0, forecast.days - 1))
              )
            ),
          }
    )
  }

  function moveKeyboard(event: KeyboardEvent<HTMLDivElement>) {
    const current = activeDay ?? Math.max(1, forecast.observed)
    const destinations: Record<string, number> = {
      home: 1,
      end: forecast.days,
      arrowright: current + 1,
      arrowup: current + 1,
      arrowleft: current - 1,
      arrowdown: current - 1,
    }
    const next = destinations[event.key.toLowerCase()]
    if (event.key === 'Escape') setActive(null)
    if (next == null) return
    event.preventDefault()
    setActive({ day: Math.max(1, Math.min(forecast.days, next)) })
  }

  const paymentPercent =
    payments && values.projected != null && values.budget != null && values.budget > 0
      ? (values.projected / values.budget) * 100
      : null
  const legend = (
    <dl className="budget-progress-legend">
      {(['budget', 'projected', 'spent'] as const).map((series) => (
        <div key={series} data-series={payments && series === 'projected' ? 'payment' : series}>
          <dt>
            <span className="budget-progress-key" aria-hidden="true" />
            {series === 'budget'
              ? referenceLabel
              : series === 'projected'
                ? payments
                  ? 'Payment'
                  : 'Projection'
                : 'Spent'}
          </dt>
          <dd>
            {values[series] == null ? (
              '—'
            ) : (
              <MoneyParts
                amount={values[series]}
                currency={plan.currency}
                options={{ maximumFractionDigits: currencyMinorUnits(plan.currency) }}
              />
            )}
            {payments && series === 'projected' && (
              <span
                className="budget-progress-payment-share"
                aria-label="Payment as percentage of statement amount"
                title="Cycle payments / statement amount"
              >
                <InstallmentProgressRing
                  current={paymentPercent ?? 0}
                  total={100}
                  size={14}
                  radius={5.5}
                  indicatorClassName="stroke-[var(--budget-progress-projected)]"
                />
                {paymentPercent == null
                  ? '—'
                  : `${paymentPercent.toLocaleString('en-HK', { maximumFractionDigits: 1 })}%`}
              </span>
            )}
          </dd>
        </div>
      ))}
    </dl>
  )

  return (
    <div className="budget-progress" data-legend-position={legendPosition}>
      {showTitle && <h4 className="text-sm font-normal text-foreground">Progress</h4>}
      <div ref={container} className="min-w-0">
        {legendPosition === 'top' && legend}
        {!available ? (
          <div className="budget-progress-empty">
            {forecast.state === 'future'
              ? 'Tracking begins when this month starts.'
              : 'Daily spending detail is unavailable.'}
          </div>
        ) : (
          <div
            className="budget-progress-plot"
            role="slider"
            tabIndex={0}
            aria-label={progressLabel ?? `${category.category_name} daily budget progress`}
            aria-orientation="horizontal"
            aria-valuemin={1}
            aria-valuemax={forecast.days}
            aria-valuenow={activeDay ?? forecast.observed}
            aria-valuetext={accessibleValue}
            onKeyDown={moveKeyboard}
            onFocus={() => setActive({ day: Math.max(1, forecast.observed) })}
            onBlur={() => setActive(null)}
          >
            <svg
              viewBox={`0 0 ${width} ${HEIGHT}`}
              className="budget-progress-chart"
              role="img"
              aria-label={`${category.category_name}: ${forecast.utilization == null ? '' : `${Math.round(forecast.utilization)}% used. `}${summary}.`}
              onPointerMove={movePointer}
              onPointerLeave={() => setActive(null)}
              onPointerCancel={() => setActive(null)}
            >
              <defs>
                <linearGradient id={`${id}-budget`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="var(--border)" stopOpacity="0.3" />
                  <stop offset="20%" stopColor="var(--border)" stopOpacity="0.1" />
                  <stop offset="60%" stopColor="var(--border)" stopOpacity="0" />
                </linearGradient>
                <linearGradient id={`${id}-spent`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="var(--budget-progress-spent)" stopOpacity="0.4" />
                  <stop offset="80%" stopColor="var(--budget-progress-spent)" stopOpacity="0" />
                </linearGradient>
                <linearGradient id={`${id}-projected`} x1="0" y1="0" x2="0" y2="1">
                  <stop
                    offset="0%"
                    stopColor="var(--budget-progress-projected)"
                    stopOpacity="0.1"
                  />
                  <stop offset="80%" stopColor="var(--budget-progress-projected)" stopOpacity="0" />
                </linearGradient>
                <linearGradient id={`${id}-fade`}>
                  <stop offset="0%" stopColor="white" />
                  <stop offset="100%" stopColor="white" stopOpacity="0" />
                </linearGradient>
                <mask
                  id={`${id}-mask`}
                  maskUnits="userSpaceOnUse"
                  x={0}
                  y={TOP}
                  width={width}
                  height={BOTTOM - TOP}
                >
                  <rect
                    x={x(exhaustionDay ?? forecast.days)}
                    y={TOP}
                    width="80"
                    height={BOTTOM - TOP}
                    fill={`url(#${id}-fade)`}
                  />
                </mask>
                <pattern
                  id={`${id}-grace-stripes`}
                  width="5"
                  height="5"
                  patternUnits="userSpaceOnUse"
                  patternTransform="rotate(28)"
                >
                  <line
                    x1="0"
                    y1="0"
                    x2="0"
                    y2="5"
                    stroke="var(--budget-progress-grace-stripe)"
                    strokeOpacity="0.16"
                    strokeWidth="2"
                  />
                </pattern>
                <pattern
                  id={`${id}-stripes`}
                  width="5"
                  height="5"
                  patternUnits="userSpaceOnUse"
                  patternTransform="rotate(28)"
                >
                  <line
                    x1="0"
                    y1="0"
                    x2="0"
                    y2="5"
                    stroke="var(--budget-progress-target)"
                    strokeWidth="3"
                  />
                </pattern>
              </defs>
              {forecast.hasBudget && (
                <Curve
                  type="monotoneX"
                  points={referencePoints}
                  baseLine={zeroY}
                  stroke="none"
                  fill={`url(#${id}-budget)`}
                />
              )}
              {Array.from(
                { length: Math.floor(forecast.days / 7) },
                (_, index) => (index + 1) * 7
              ).map((day) => (
                <line
                  key={day}
                  x1={x(day)}
                  x2={x(day)}
                  y1={TOP}
                  y2={BOTTOM}
                  className="budget-progress-guide"
                />
              ))}
              {gracePeriod && gracePeriod.endDay > gracePeriod.startDay && (
                <g aria-label="Payment window">
                  <g aria-label="Statement cycle">
                    <line
                      x1={0}
                      x2={0}
                      y1={TOP - 8}
                      y2={BOTTOM}
                      className="budget-progress-crosshair"
                    />
                    <text x={10} y={TOP - 12} className="budget-progress-axis">
                      {`${formatDate(plan.period_start)} – ${formatDate(budgetDayDate(plan, gracePeriod.startDay))}`}
                    </text>
                  </g>
                  <rect
                    x={x(gracePeriod.startDay)}
                    y={TOP}
                    width={x(gracePeriod.endDay) - x(gracePeriod.startDay)}
                    height={BOTTOM - TOP}
                    fill={`url(#${id}-grace-stripes)`}
                  />
                  <line
                    x1={x(gracePeriod.startDay)}
                    x2={x(gracePeriod.startDay)}
                    y1={TOP - 8}
                    y2={BOTTOM}
                    className="budget-progress-crosshair"
                  />
                  <text
                    x={x(gracePeriod.startDay) + 10}
                    y={TOP - 12}
                    className="budget-progress-axis"
                  >
                    Payment window
                  </text>
                </g>
              )}
              {exhaustionDay != null && (
                <g data-budget-exhaustion={forecast.exhaustionDate}>
                  <rect
                    x={x(exhaustionDay)}
                    y={TOP}
                    width={width - x(exhaustionDay)}
                    height={BOTTOM - TOP}
                    fill={`url(#${id}-stripes)`}
                    mask={`url(#${id}-mask)`}
                  />
                  <line
                    x1={x(exhaustionDay)}
                    x2={x(exhaustionDay)}
                    y1={TOP}
                    y2={BOTTOM}
                    className="budget-progress-target"
                  />
                </g>
              )}
              <Curve
                type="monotoneX"
                points={actualPoints}
                baseLine={zeroY}
                stroke="none"
                fill={`url(#${id}-spent)`}
              />
              <Curve
                type="linear"
                points={projectedPoints}
                baseLine={zeroY}
                stroke="none"
                fill={`url(#${id}-projected)`}
              />
              {average != null && (
                <g>
                  <line
                    x1={0}
                    x2={width}
                    y1={BOTTOM - dailyHeight(average)}
                    y2={BOTTOM - dailyHeight(average)}
                    className="budget-progress-daily-average"
                    aria-label={`Daily average: ${averageAmount}`}
                  />
                </g>
              )}
              {dailyBars
                .filter((point) => point.spent !== 0 || point.payment > 0)
                .map((point) => {
                  const left = Math.max(0, Math.min(width - barWidth, x(point.day) - barWidth / 2))
                  const spentHeight = dailyHeight(point.spent)
                  const opacity =
                    ((activeActual?.amount ?? 0) !== 0 ||
                      (payments?.daily[(activeDay ?? 0) - 1] ?? 0) > 0) &&
                    activeDay !== point.day
                      ? 0.5
                      : 1
                  const segmentPath = (bottom: number, height: number, rounded: boolean) => {
                    const top = bottom - height
                    const radius = rounded ? Math.min(3, barWidth / 2, height) : 0
                    return `M${left},${bottom} V${top + radius} Q${left},${top} ${left + radius},${top} H${left + barWidth - radius} Q${left + barWidth},${top} ${left + barWidth},${top + radius} V${bottom} Z`
                  }
                  return (
                    <g key={point.day} data-bar-day={point.day}>
                      {point.spent !== 0 && (
                        <path
                          d={segmentPath(BOTTOM, spentHeight, point.payment === 0)}
                          className="budget-progress-bar"
                          opacity={opacity}
                          data-refund={point.spent < 0}
                          aria-label={`${formatDate(budgetDayDate(plan, point.day))}: ${point.spent} ${plan.currency}`}
                        />
                      )}
                      {point.payment > 0 && (
                        <path
                          d={segmentPath(BOTTOM - spentHeight, dailyHeight(point.payment), true)}
                          className="budget-progress-payment-bar"
                          opacity={opacity}
                          aria-label={`${formatDate(budgetDayDate(plan, point.day))}: Payment ${point.payment} ${plan.currency}`}
                        />
                      )}
                    </g>
                  )
                })}
              {percentileLines.map((point) => (
                <line
                  key={point.label}
                  data-percentile={point.label}
                  data-percentile-amount={point.amount}
                  x1="0"
                  x2={width}
                  y1={y(point.amount)}
                  y2={y(point.amount)}
                  className="budget-progress-percentile"
                />
              ))}
              {forecast.hasBudget && (
                <Curve
                  type="monotoneX"
                  points={referencePoints}
                  className="budget-progress-line budget-progress-budget"
                />
              )}
              <Curve
                type="monotoneX"
                points={actualPoints}
                className="budget-progress-line budget-progress-spent"
              />
              <Curve
                type="linear"
                points={projectedPoints}
                className="budget-progress-line budget-progress-projected"
              />
              {payments && (
                <>
                  <Curve
                    type="monotoneX"
                    points={paymentPoints}
                    className="budget-progress-line budget-progress-payment"
                  />
                  {observedPayments.length > 0 && (
                    <circle
                      cx={x(observedPayments.length)}
                      cy={y(observedPayments[observedPayments.length - 1])}
                      r={3}
                      className="budget-progress-payment-dot"
                      data-endpoint="true"
                      aria-label={`${formatDate(budgetDayDate(plan, observedPayments.length))}: Cumulative payment ${observedPayments[observedPayments.length - 1]} ${plan.currency}`}
                    />
                  )}
                </>
              )}
              {last && (
                <circle
                  cx={x(last.day)}
                  cy={y(last.cumulative)}
                  r="2.5"
                  className="budget-progress-dot"
                />
              )}
              {markers.map((marker) => (
                <path
                  key={marker.kind}
                  d={DIAMOND}
                  className="budget-progress-milestone"
                  data-kind={marker.kind}
                  transform={`translate(${x(marker.day) - 4} ${BOTTOM + 1}) scale(0.5)`}
                />
              ))}
              {average != null && (
                <text
                  x={width / 2}
                  y="192"
                  textAnchor="middle"
                  className="budget-progress-daily-average-label"
                >
                  {`┄  Daily Average ${averageAmount}`}
                </text>
              )}
              <text x="0" y="192" className="budget-progress-axis">
                {formatDate(plan.period_start)}
              </text>
              <text x={width} y="192" textAnchor="end" className="budget-progress-axis">
                {formatDate(plan.period_end)}
              </text>
              {active && (
                <line
                  x1={activeX}
                  x2={activeX}
                  y1={TOP}
                  y2={BOTTOM}
                  className="budget-progress-crosshair"
                />
              )}
            </svg>
            {active && (
              <ProgressTooltip
                x={activeX}
                width={width}
                date={activeDate}
                marker={activeMarker}
                exhausted={forecast.exhausted}
                amount={activeActual?.amount ?? activeProjected}
                currency={plan.currency}
                projected={activeProjected != null}
                referenceLabel={referenceLabel}
                observationLabel={observationLabel}
                paymentAmount={activeDay == null ? null : payments?.daily[activeDay - 1]}
              />
            )}
          </div>
        )}
      </div>
      {(legendPosition === 'bottom' || legendPosition === 'right') &&
        (legendAction ? (
          <div className="min-w-0">
            {legend}
            <div className="mt-5 flex w-full">{legendAction}</div>
          </div>
        ) : (
          legend
        ))}
      {showPercentiles && (
        <fieldset className="mt-5 space-y-1" aria-label="Historical monthly spending percentiles">
          {percentiles.map((point) => {
            const enabled = available && point.amount != null
            const selected = enabled && visiblePercentiles.includes(point.label)
            return (
              <button
                key={point.label}
                type="button"
                className="budget-percentile-row"
                data-percentile={point.label}
                aria-pressed={selected}
                aria-label={`Show ${point.label} on chart`}
                disabled={!enabled}
                title="Historical monthly spending"
                onClick={() =>
                  setVisiblePercentiles((current) =>
                    current.includes(point.label)
                      ? current.filter((label) => label !== point.label)
                      : [...current, point.label]
                  )
                }
              >
                <span className="flex items-center gap-2">
                  <span className="budget-percentile-key" aria-hidden />
                  <span>{point.label}</span>
                </span>
                <span className="tabular-nums">
                  {point.amount == null ? (
                    '—'
                  ) : (
                    <MoneyParts
                      amount={point.amount}
                      currency={plan.currency}
                      options={{ maximumFractionDigits: currencyMinorUnits(plan.currency) }}
                    />
                  )}
                </span>
              </button>
            )
          })}
        </fieldset>
      )}
    </div>
  )
}
