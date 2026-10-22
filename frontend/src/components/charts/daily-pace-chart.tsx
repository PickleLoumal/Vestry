import { type ReactElement, type SVGProps, useId, useState } from 'react'
import {
  Bar,
  BarChart,
  Cell,
  Rectangle,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
} from 'recharts'
import './daily-pace-chart.css'

type PaceRow = { date: string; [key: string]: unknown }

// Recharts forwards these SVG attributes, although its chart typings omit them.
// A height resize must not uniformly shrink and recenter the x axis while the
// CSS viewport leads the asynchronously updated viewBox.
const CHART_SURFACE_PROPS = {
  preserveAspectRatio: 'none',
} satisfies Pick<SVGProps<SVGSVGElement>, 'preserveAspectRatio'>

function activityRows(
  data: PaceRow[],
  actualKey: string,
  projectedKey: string,
  comparisonKey: string | undefined,
  today: string
) {
  const amount = (row: PaceRow, key: string | undefined) =>
    key != null && typeof row[key] === 'number' && Number.isFinite(row[key])
      ? (row[key] as number)
      : null
  return data.map((row) => {
    const actual = amount(row, actualKey)
    const projected = amount(row, projectedKey)
    return {
      ...row,
      __paceTotal:
        row.date < today
          ? actual
          : row.date > today
            ? projected
            : actual != null && projected != null
              ? actual + projected
              : null,
      __paceComparable:
        row.date === today ? actual : row.date < today ? amount(row, comparisonKey) : null,
    }
  })
}

function ActivityDateTick({
  x,
  y,
  payload,
  today,
  formatter,
}: {
  x?: number
  y?: number
  payload?: { value: string }
  today: string
  formatter?: (date: string) => string
}) {
  if (!payload) return null
  return (
    <text
      x={x}
      y={y}
      dy={9}
      textAnchor="middle"
      fill={payload.value === today ? 'var(--pace-activity-blue)' : 'var(--muted-foreground)'}
      fontSize={11}
      fontWeight={500}
    >
      {formatter?.(payload.value) ?? payload.value}
    </text>
  )
}

/** Label every third month from the window start, without endpoint exceptions. */
export function getSpacedDateTicks(data: { date: string }[]): string[] {
  return data.filter((_, index) => index % 3 === 0).map((point) => point.date)
}

function SelectablePaceBar({
  x,
  y,
  width,
  height,
  fill,
  fillOpacity,
  payload,
  onSelectDate,
  dateLabel,
  valueKey,
  radius = [3, 3, 0, 0],
}: {
  x?: number
  y?: number
  width?: number
  height?: number
  fill?: string
  fillOpacity?: number
  payload?: { date: string; [key: string]: unknown }
  valueKey: string
  radius?: [number, number, number, number]
  onSelectDate: (date: string) => void
  dateLabel?: (date: string) => string
}) {
  if (!payload || payload[valueKey] == null) return null
  const label = `Select ${dateLabel?.(payload.date) ?? payload.date}`
  return (
    // biome-ignore lint/a11y/useSemanticElements: SVG bars require an SVG group for keyboard selection.
    <g
      role="button"
      tabIndex={0}
      aria-label={label}
      className="cursor-pointer outline-none focus-visible:stroke-foreground focus-visible:stroke-2"
      onClick={() => onSelectDate(payload.date)}
      onKeyDown={(event) => {
        if (event.key !== 'Enter' && event.key !== ' ') return
        event.preventDefault()
        onSelectDate(payload.date)
      }}
    >
      <Rectangle
        x={x}
        y={height === 0 && y != null ? y - 2 : y}
        width={width}
        height={height === 0 ? 2 : height}
        fill={fill}
        fillOpacity={fillOpacity}
        radius={radius}
      />
    </g>
  )
}

/** Shared daily actual / projected bars used by usage and account forecasts. */
export function DailyPaceChart({
  data,
  actualKey,
  projectedKey,
  today,
  pace,
  tooltip,
  showDateAxis = false,
  blueToday = false,
  dateAxisPosition = 'bottom',
  dateAxisForeground = false,
  allDateTicks = false,
  dateFormatter,
  spacedDateTicks,
  onSelectDate,
  dateLabel,
  appearance = 'default',
  comparisonKey,
}: {
  data: { date: string; [key: string]: unknown }[]
  actualKey: string
  projectedKey: string
  today: string
  pace: number | null
  tooltip: ReactElement
  showDateAxis?: boolean
  blueToday?: boolean
  dateAxisPosition?: 'top' | 'bottom'
  dateAxisForeground?: boolean
  allDateTicks?: boolean
  dateFormatter?: (date: string) => string
  spacedDateTicks?: boolean
  onSelectDate?: (date: string) => void
  dateLabel?: (date: string) => string
  appearance?: 'default' | 'activity'
  comparisonKey?: string
}) {
  const activity = appearance === 'activity'
  const [containerWidth, setContainerWidth] = useState(0)
  const reservedRight = activity
    ? Math.min(containerWidth / 6, Math.max(0, containerWidth - data.length * 28))
    : 0
  const barWidth =
    containerWidth > 0
      ? Math.max(
          6,
          Math.min(40, ((containerWidth - reservedRight) / Math.max(1, data.length)) * 0.58)
        )
      : 24
  const radius: [number, number, number, number] = activity ? [6, 6, 6, 6] : [3, 3, 0, 0]
  const selectableShape = (valueKey: string) =>
    onSelectDate ? (
      <SelectablePaceBar
        onSelectDate={onSelectDate}
        dateLabel={dateLabel}
        valueKey={valueKey}
        radius={radius}
      />
    ) : undefined
  const dateTicks = spacedDateTicks ? getSpacedDateTicks(data) : undefined
  const todayGradientId = `daily-pace-today-${useId()}`
  const comparisonGradientId = `daily-pace-comparison-${useId()}`
  const todayFill = blueToday ? `url(#${todayGradientId})` : 'var(--foreground)'
  return (
    <ResponsiveContainer
      width="100%"
      height="100%"
      onResize={activity ? setContainerWidth : undefined}
    >
      <BarChart
        {...CHART_SURFACE_PROPS}
        data={activity ? activityRows(data, actualKey, projectedKey, comparisonKey, today) : data}
        accessibilityLayer
        className={
          activity
            ? 'pace-activity-palette'
            : '[--today-bar-top:#a5d8ff] [--today-bar-middle:#4585ed] [--today-bar-bottom:#173e8c] dark:[--today-bar-top:#d2edff] dark:[--today-bar-middle:#6b9fff] dark:[--today-bar-bottom:#284eaa]'
        }
        margin={{ top: activity ? 24 : 8, right: 0, bottom: 0, left: 0 }}
        barCategoryGap="16%"
        barSize={activity ? barWidth : undefined}
        barGap={activity ? -barWidth : 4}
      >
        {blueToday && (
          <defs>
            <linearGradient id={todayGradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--today-bar-top)" />
              <stop offset="42%" stopColor="var(--today-bar-middle)" />
              <stop offset="100%" stopColor="var(--today-bar-bottom)" />
            </linearGradient>
          </defs>
        )}
        {activity && (
          <defs>
            <linearGradient id={comparisonGradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--pace-activity-comparison-top)" />
              <stop offset="100%" stopColor="var(--pace-activity-comparison-bottom)" />
            </linearGradient>
          </defs>
        )}
        {showDateAxis && (
          <XAxis
            dataKey="date"
            padding={activity ? { left: 0, right: reservedRight } : undefined}
            tickFormatter={dateFormatter}
            ticks={dateTicks}
            axisLine={false}
            tickLine={false}
            orientation={dateAxisPosition}
            tick={
              activity ? (
                <ActivityDateTick today={today} formatter={dateFormatter} />
              ) : (
                {
                  fill: dateAxisForeground ? 'var(--foreground)' : 'var(--muted-foreground)',
                  fontSize: 12,
                }
              )
            }
            tickMargin={10}
            minTickGap={24}
            interval={dateTicks || allDateTicks ? 0 : 'preserveStartEnd'}
            height={32}
          />
        )}
        <Tooltip content={tooltip} cursor={{ fill: 'var(--muted)', opacity: 0.5 }} />
        {activity ? (
          <>
            <Bar
              shape={selectableShape('__paceTotal')}
              dataKey="__paceTotal"
              radius={radius}
              isAnimationActive={false}
            >
              {data.map((row) => (
                <Cell
                  key={row.date}
                  fill={
                    row.date === today
                      ? todayFill
                      : row.date > today
                        ? 'var(--muted-foreground)'
                        : 'var(--pace-activity-total)'
                  }
                  fillOpacity={row.date === today ? 0.22 : row.date > today ? 0.12 : 1}
                />
              ))}
            </Bar>
            <Bar
              shape={selectableShape('__paceComparable')}
              dataKey="__paceComparable"
              radius={radius}
              isAnimationActive={false}
            >
              {data.map((row) => (
                <Cell
                  key={row.date}
                  fill={row.date === today ? todayFill : `url(#${comparisonGradientId})`}
                />
              ))}
            </Bar>
          </>
        ) : (
          <>
            <Bar
              shape={selectableShape(actualKey)}
              dataKey={actualKey}
              stackId="pace"
              radius={[3, 3, 0, 0]}
              isAnimationActive={false}
            >
              {data.map((day) => (
                <Cell
                  key={day.date}
                  fill={day.date === today ? todayFill : 'var(--muted-foreground)'}
                  fillOpacity={day.date === today ? 1 : 0.35}
                />
              ))}
            </Bar>
            <Bar
              shape={selectableShape(projectedKey)}
              dataKey={projectedKey}
              stackId="pace"
              radius={[3, 3, 0, 0]}
              isAnimationActive={false}
              fill="var(--muted-foreground)"
              fillOpacity={0.12}
            />
          </>
        )}
        {pace != null && (
          <ReferenceLine
            y={pace}
            stroke="var(--muted-foreground)"
            strokeDasharray={activity ? undefined : '3 3'}
            strokeWidth={activity ? 3 : 1}
            strokeOpacity={activity ? 0.18 : 1}
            label={
              activity
                ? {
                    value: 'Average',
                    position: 'insideBottomRight',
                    fill: 'var(--muted-foreground)',
                    fontSize: 11,
                    offset: 8,
                  }
                : undefined
            }
          />
        )}
      </BarChart>
    </ResponsiveContainer>
  )
}
