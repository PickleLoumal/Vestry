import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { useId } from 'react'
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { roundGoalDecimal } from './goalDecimal'
const CODEX_CHART_BLUE = '#2e9bf4'
const GOAL_MONEY_FORMAT = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const
export type MetricPoint = {
  date: string
  label: string
  value: number | null
  raw: string | null
  health: string
}

function goalTrendGradientOffset(points: MetricPoint[], baseline: number | null): number | null {
  if (baseline === null) return null
  const values = points.flatMap((point) => (point.value === null ? [] : [point.value]))
  const minimum = Math.min(...values)
  const maximum = Math.max(...values)
  if (!Number.isFinite(minimum) || !Number.isFinite(maximum)) return null
  if (minimum === maximum) return minimum < baseline ? 0 : 100
  return Math.min(100, Math.max(0, ((maximum - baseline) / (maximum - minimum)) * 100))
}

export function GoalMetricTrendLine({
  points,
  baseline,
  color,
  strokeWidth,
  activeDot,
  baselineLabel,
  layerByBaseline = false,
}: {
  points: MetricPoint[]
  baseline: number | null
  color: string
  strokeWidth: number
  activeDot: false | { r: number; fill: string; stroke: string; strokeWidth: number }
  baselineLabel?: string
  layerByBaseline?: boolean
}) {
  const gradientId = `goal-trend-${useId().replace(/:/g, '')}`
  const gradientOffset = layerByBaseline ? goalTrendGradientOffset(points, baseline) : null
  const stroke = gradientOffset === null ? color : `url(#${gradientId})`

  return (
    <>
      {gradientOffset === null ? null : (
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset={`${gradientOffset}%`} stopColor={color} />
            <stop offset={`${gradientOffset}%`} stopColor="#ef4444" />
          </linearGradient>
        </defs>
      )}
      <Line
        type="monotone"
        dataKey="value"
        stroke={stroke}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
        dot={false}
        activeDot={activeDot}
        connectNulls
        isAnimationActive={false}
      />
      {baseline === null ? null : (
        <ReferenceLine
          y={baseline}
          stroke={baselineLabel ? 'var(--muted-foreground)' : 'var(--border-strong)'}
          strokeDasharray={baselineLabel ? '4 4' : '2 3'}
          ifOverflow="extendDomain"
          label={
            baselineLabel
              ? {
                  value: baselineLabel,
                  position: 'insideTopRight',
                  fill: 'var(--muted-foreground)',
                  fontSize: 11,
                }
              : undefined
          }
        />
      )}
    </>
  )
}
export function formatMetric(value: string | null | undefined, unit: string) {
  if (value == null) return '—'
  const rounded = roundGoalDecimal(value, 2) ?? value
  if (isMoneyUnit(unit)) return moneyDisplayString(rounded, unit, GOAL_MONEY_FORMAT)
  const formatted = moneyDisplayString(rounded, null, GOAL_MONEY_FORMAT)
  return unit === 'percent'
    ? `${formatted}%`
    : unit === 'months'
      ? `${formatted} months`
      : unit
        ? `${formatted} ${unit}`
        : formatted
}

export function isMoneyUnit(unit: string) {
  return /^[A-Z]{3}$/.test(unit)
}

function formatGoalAxisTick(value: number, unit: string) {
  if (!Number.isFinite(value)) return '—'
  const formatted = moneyDisplayString(value, null, GOAL_MONEY_FORMAT)
  if (unit === 'percent') return `${formatted}%`
  if (unit === 'months') return `${formatted} mo`
  return formatted
}

function goalYAxisWidth(points: MetricPoint[], baseline: number | null, unit: string) {
  const labels = points.flatMap((point) =>
    point.value === null ? [] : [formatGoalAxisTick(point.value, unit)]
  )
  if (baseline !== null) labels.push(formatGoalAxisTick(baseline, unit))
  const longest = Math.max(0, ...labels.map((label) => label.length))
  return Math.max(56, Math.ceil((longest + 2) * 6))
}

export function GoalMetricValue({
  value,
  unit,
  className,
}: {
  value: string | null | undefined
  unit: string
  className?: string
}) {
  if (value == null) return <span className={className}>—</span>
  const rounded = roundGoalDecimal(value, 2)
  if (rounded == null) return <span className={className}>—</span>
  if (isMoneyUnit(unit)) {
    return (
      <MoneyParts
        amount={rounded}
        currency={unit}
        options={GOAL_MONEY_FORMAT}
        className={className}
      />
    )
  }
  return <span className={className}>{formatMetric(rounded, unit)}</span>
}

export function GoalMetricTooltip({
  active,
  payload,
  label,
  unit,
  color = CODEX_CHART_BLUE,
}: {
  active?: boolean
  payload?: Array<{ payload: MetricPoint }>
  label: string
  unit: string
  color?: string
}) {
  const point = payload?.[0]?.payload
  if (!active || !point) return null
  return (
    <div className="grid items-start gap-1.5 rounded-md bg-background px-3 py-2 text-xs leading-4 text-foreground shadow-lg ring-1 ring-foreground/10">
      <div className="flex w-full flex-wrap items-center gap-1.5">
        <span
          aria-hidden
          className="size-1.5 shrink-0 rounded-full"
          style={{ backgroundColor: color }}
        />
        <div className="flex flex-1 items-center justify-between gap-3">
          <span className="text-muted-foreground">{label}</span>
          <GoalMetricValue value={point.raw} unit={unit} className="font-medium tabular-nums" />
        </div>
      </div>
    </div>
  )
}

export function GoalMetricChart({
  points,
  baseline = null,
  unit,
  title,
  color = CODEX_CHART_BLUE,
  baselineLabel,
}: {
  points: MetricPoint[]
  baseline?: number | null
  unit: string
  title: string
  color?: string
  baselineLabel?: string
}) {
  return (
    <figure className="h-72" aria-label={`${title} over time chart`}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={points} margin={{ top: 8, right: 20, bottom: 4, left: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 4" />
          <XAxis
            dataKey="label"
            axisLine={false}
            tickLine={false}
            tickMargin={8}
            fontSize={11}
            stroke="var(--muted-foreground)"
          />
          <YAxis
            axisLine={false}
            tickLine={false}
            width={goalYAxisWidth(points, baseline, unit)}
            fontSize={11}
            stroke="var(--muted-foreground)"
            domain={['auto', 'auto']}
            niceTicks="snap125"
            tickCount={5}
            tickFormatter={(value: number) => formatGoalAxisTick(value, unit)}
          />
          <Tooltip
            content={<GoalMetricTooltip label={title} unit={unit} color={color} />}
            cursor={{ stroke: 'var(--border)', strokeWidth: 1 }}
            animationDuration={0}
            isAnimationActive={false}
            offset={6}
          />
          <GoalMetricTrendLine
            points={points}
            baseline={baseline}
            color={color}
            strokeWidth={2}
            activeDot={{
              r: 4,
              fill: color,
              stroke: 'var(--background)',
              strokeWidth: 2,
            }}
            baselineLabel={baselineLabel}
          />
        </LineChart>
      </ResponsiveContainer>
    </figure>
  )
}
