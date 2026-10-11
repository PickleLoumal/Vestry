import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { type CSSProperties, type ReactNode, useState } from 'react'
import {
  type ActivityData,
  type ActivityView,
  bookkeepingActivityChart,
} from './bookkeepingActivityChart'
import './BookkeepingActivity.css'

function dayLabel(date: string, count: number, view: ActivityView, unit: 'transaction' | 'token') {
  const label = new Date(`${date}T00:00:00Z`).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  })
  const period =
    view === 'daily' ? label : `${view === 'weekly' ? 'Week of' : 'Through week of'} ${label}`
  const value = count.toLocaleString(
    'en-US',
    unit === 'token' ? { notation: 'compact', maximumFractionDigits: 1 } : undefined
  )
  return `${value} ${unit}${count === 1 ? '' : 's'} · ${period}`
}

function ActivityTooltip({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Tooltip className="size-full">
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={label}
          className="block size-full rounded-[4px] border-0 bg-transparent p-0 text-left focus-visible:outline focus-visible:outline-2"
        >
          {children}
        </button>
      </TooltipTrigger>
      <TooltipContent variant="compact">{label}</TooltipContent>
    </Tooltip>
  )
}

export function ActivityHeatmap({
  data,
  view,
  unit = 'transaction',
  label,
}: { data: ActivityData; view: ActivityView; unit?: 'transaction' | 'token'; label: string }) {
  const [hoveredColumn, setHoveredColumn] = useState<number | null>(null)
  const chart = bookkeepingActivityChart(data, view)
  return (
    <div
      className="bookkeeping-activity-chart flex flex-col gap-2"
      data-view={view}
      role="img"
      aria-label={label}
    >
      <div className="relative">
        <div
          className="grid grid-flow-col grid-rows-[repeat(7,minmax(1px,1fr))] gap-[3px]"
          style={{ gridTemplateColumns: `repeat(${chart.columns}, minmax(1px, 1fr))` }}
        >
          {chart.levels.map((level, index) => {
            const date = chart.dates[index]
            if (view === 'daily' && date > data.end_date) return null
            const column = Math.floor(index / 7)
            const hovered = view !== 'daily' && hoveredColumn === column
            const color = hovered
              ? level > 0
                ? 'var(--color-chart-sequential-4)'
                : 'color-mix(in srgb, var(--profile-usage-level-4) 14%, var(--profile-usage-level-0))'
              : `var(--profile-usage-level-${level})`
            const cell = (
              <div key={`${view}-${date}`} className="aspect-square w-full">
                <div
                  className="bookkeeping-activity-animated-cell size-full"
                  style={{ animationDelay: `${column * 8 + (index % 7) * 12}ms` }}
                >
                  <div
                    className="bookkeeping-activity-cell pointer-events-none size-full rounded-[4px]"
                    data-level={level}
                    style={{ '--activity-cell-color': color } as CSSProperties}
                  />
                </div>
              </div>
            )
            return view === 'daily' ? (
              <ActivityTooltip
                key={`${view}-${date}`}
                label={dayLabel(date, chart.counts[index], view, unit)}
              >
                {cell}
              </ActivityTooltip>
            ) : (
              <div key={`${view}-${date}`}>{cell}</div>
            )
          })}
        </div>
        {view !== 'daily' && (
          <div className="pointer-events-none absolute inset-0 flex">
            {chart.values.map((count, column) => (
              <div
                key={chart.dates[column * 7]}
                className="pointer-events-auto h-full min-w-px flex-1"
                onMouseEnter={() => setHoveredColumn(column)}
                onMouseLeave={() => setHoveredColumn(null)}
                onFocus={() => setHoveredColumn(column)}
                onBlur={() => setHoveredColumn(null)}
              >
                <ActivityTooltip label={dayLabel(chart.dates[column * 7], count, view, unit)}>
                  <div className="size-full" />
                </ActivityTooltip>
              </div>
            ))}
          </div>
        )}
      </div>
      <div className="flex items-center justify-between text-xs leading-4 text-muted-foreground">
        {chart.months.map((month) => (
          <span key={month.date}>{month.label}</span>
        ))}
      </div>
    </div>
  )
}

export function ActivityViewSelector({
  view,
  onChange,
}: { view: ActivityView; onChange: (view: ActivityView) => void }) {
  return (
    <div className="flex items-center gap-3 pr-4">
      {(['daily', 'weekly', 'cumulative'] as const).map((period) => (
        <button
          key={period}
          type="button"
          aria-pressed={view === period}
          className={`cursor-pointer rounded-sm text-sm select-none focus-visible:outline focus-visible:outline-2 ${view === period ? 'text-foreground' : 'text-muted-foreground'}`}
          onClick={() => onChange(period)}
        >
          {period === 'daily' ? 'Daily' : period === 'weekly' ? 'Weekly' : 'Cumulative'}
        </button>
      ))}
    </div>
  )
}
