import { type ReactElement, useId } from 'react'
import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis } from 'recharts'

/** Label every third month from the window start, without endpoint exceptions. */
export function getSpacedDateTicks(data: { date: string }[]): string[] {
  return data.filter((_, index) => index % 3 === 0).map(point => point.date)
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
}) {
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
            tick={{ fill: dateAxisForeground ? 'var(--foreground)' : 'var(--muted-foreground)', fontSize: 12 }}
            tickMargin={10}
            minTickGap={24}
            interval={dateTicks || allDateTicks ? 0 : 'preserveStartEnd'}
            height={32}
          />
        )}
        <Tooltip content={tooltip} cursor={{ fill: 'var(--muted)', opacity: 0.5 }} />
        <Bar dataKey={actualKey} stackId="pace" radius={[3, 3, 0, 0]} isAnimationActive={false}>
          {data.map((day) => (
            <Cell
              key={day.date}
              fill={day.date === today ? todayFill : 'var(--muted-foreground)'}
              fillOpacity={day.date === today ? 1 : 0.35}
            />
          ))}
        </Bar>
        <Bar
          dataKey={projectedKey}
          stackId="pace"
          radius={[3, 3, 0, 0]}
          isAnimationActive={false}
          fill="var(--muted-foreground)"
          fillOpacity={0.12}
        />
        {pace != null && <ReferenceLine y={pace} stroke="var(--muted-foreground)" strokeDasharray="3 3" />}
      </BarChart>
    </ResponsiveContainer>
  )
}
