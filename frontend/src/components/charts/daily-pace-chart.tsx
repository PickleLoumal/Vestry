import { type ReactElement, useId } from 'react'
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
}: {
  x?: number
  y?: number
  width?: number
  height?: number
  fill?: string
  fillOpacity?: number
  payload?: { date: string; [key: string]: unknown }
  valueKey: string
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
      <title>{label}</title>
      <Rectangle
        x={x}
        y={height === 0 && y != null ? y - 2 : y}
        width={width}
        height={height === 0 ? 2 : height}
        fill={fill}
        fillOpacity={fillOpacity}
        radius={[3, 3, 0, 0]}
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
}) {
  const selectableShape = (valueKey: string) =>
    onSelectDate ? (
      <SelectablePaceBar onSelectDate={onSelectDate} dateLabel={dateLabel} valueKey={valueKey} />
    ) : undefined
  const dateTicks = spacedDateTicks ? getSpacedDateTicks(data) : undefined
  const todayGradientId = `daily-pace-today-${useId()}`
  const todayFill = blueToday ? `url(#${todayGradientId})` : 'var(--foreground)'
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart
        data={data}
        accessibilityLayer
        className="[--today-bar-top:#a5d8ff] [--today-bar-middle:#4585ed] [--today-bar-bottom:#173e8c] dark:[--today-bar-top:#d2edff] dark:[--today-bar-middle:#6b9fff] dark:[--today-bar-bottom:#284eaa]"
        margin={{ top: 8, right: 0, bottom: 0, left: 0 }}
        barCategoryGap="16%"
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
        {showDateAxis && (
          <XAxis
            dataKey="date"
            tickFormatter={dateFormatter}
            ticks={dateTicks}
            axisLine={false}
            tickLine={false}
            orientation={dateAxisPosition}
            tick={{
              fill: dateAxisForeground ? 'var(--foreground)' : 'var(--muted-foreground)',
              fontSize: 12,
            }}
            tickMargin={10}
            minTickGap={24}
            interval={dateTicks || allDateTicks ? 0 : 'preserveStartEnd'}
            height={32}
          />
        )}
        <Tooltip content={tooltip} cursor={{ fill: 'var(--muted)', opacity: 0.5 }} />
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
        {pace != null && (
          <ReferenceLine y={pace} stroke="var(--muted-foreground)" strokeDasharray="3 3" />
        )}
      </BarChart>
    </ResponsiveContainer>
  )
}
