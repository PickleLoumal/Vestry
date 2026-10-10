import { cn } from '@/lib/utils'
import type { CSSProperties, ReactNode } from 'react'

export interface StatementTimelineDay {
  key: string
  dateLabel: string
  weekday: string
  isToday?: boolean
  count?: number | string
  summary?: ReactNode
  children: ReactNode
}

export interface StatementTimelineProps {
  days: StatementTimelineDay[]
  className?: string
  dayClassName?: string
  layout?: 'header' | 'date-aside'
}

function TimelineRail({
  isLastGroup,
  isToday,
  dateAside,
}: {
  isLastGroup: boolean
  isToday: boolean
  dateAside: boolean
}) {
  return (
    <div className={cn('relative', dateAside && 'col-start-2 row-start-1')}>
      {!isLastGroup ? (
        <span
          aria-hidden
          className="absolute left-[var(--timeline-x)] top-[var(--timeline-node-y)] w-px -translate-x-1/2 bg-muted"
          style={{ bottom: 'calc(-1 * var(--timeline-node-y))' }}
        />
      ) : null}
      <div className={cn('relative w-full', dateAside ? 'h-12' : 'h-9')}>
        <span
          aria-hidden
          className={cn(
            'absolute left-[var(--timeline-x)] top-1/2 z-10 size-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full border',
            isToday ? 'border-foreground bg-inverse' : 'border-border-strong bg-background'
          )}
        />
      </div>
    </div>
  )
}

function TimelineDateAside({ day }: { day: StatementTimelineDay }) {
  return (
    <div className="col-start-1 row-start-1 min-w-0 pt-3 text-right">
      <div className="flex min-w-0 items-baseline justify-end gap-2">
        <h3 className="whitespace-nowrap text-[14px] font-normal tracking-tight text-foreground tabular-nums">
          {day.dateLabel}
        </h3>
        {day.count != null ? (
          <span className="text-[12px] tabular-nums text-subtle">{day.count}</span>
        ) : null}
      </div>
      <div className="mt-0.5 flex min-w-0 flex-col items-end gap-1">
        <span className="truncate text-[12px] text-muted-foreground">{day.weekday}</span>
        {day.summary ? <div>{day.summary}</div> : null}
      </div>
    </div>
  )
}

function TimelineDateHeader({ day }: { day: StatementTimelineDay }) {
  return (
    <div className="flex min-h-9 items-center justify-between gap-3">
      <div className="flex min-w-0 items-baseline gap-2">
        <h3 className="whitespace-nowrap text-[14px] font-normal tracking-tight text-foreground tabular-nums">
          {day.dateLabel}
        </h3>
        <span className="truncate text-[13px] text-muted-foreground">{day.weekday}</span>
        {day.count != null ? (
          <span className="text-[12px] tabular-nums text-subtle">{day.count}</span>
        ) : null}
      </div>
      {day.summary ? <div className="shrink-0">{day.summary}</div> : null}
    </div>
  )
}

function TimelineDayRow({
  day,
  isLastGroup,
  dayClassName,
  layout,
}: {
  day: StatementTimelineDay
  isLastGroup: boolean
  dayClassName?: string
  layout: NonNullable<StatementTimelineProps['layout']>
}) {
  const dateAside = layout === 'date-aside'

  return (
    <section
      data-timeline-layout={layout}
      className={cn(
        'grid',
        dateAside
          ? 'grid-cols-[5rem_20px_minmax(0,1fr)] gap-x-8'
          : 'grid-cols-[20px_minmax(0,1fr)] gap-2',
        dayClassName
      )}
    >
      <TimelineRail
        isLastGroup={isLastGroup}
        isToday={Boolean(day.isToday)}
        dateAside={dateAside}
      />
      {dateAside ? <TimelineDateAside day={day} /> : null}
      <div className={cn('min-w-0 pb-7', dateAside && 'col-start-3 row-start-1 self-start')}>
        {!dateAside ? <TimelineDateHeader day={day} /> : null}
        {day.children}
      </div>
    </section>
  )
}

/**
 * Shared statement-style day timeline: a quiet day rail, one node per day,
 * compact date header, then caller-owned rows.
 */
export function StatementTimeline({
  days,
  className,
  dayClassName,
  layout = 'header',
}: StatementTimelineProps) {
  if (days.length === 0) return null

  const dateAside = layout === 'date-aside'

  return (
    <div
      className={cn('relative', className)}
      style={
        {
          '--timeline-x': dateAside ? '10px' : '3px',
          '--timeline-node-y': dateAside ? '24px' : '18px',
        } as CSSProperties
      }
    >
      {days.map((day, index) => (
        <TimelineDayRow
          key={day.key}
          day={day}
          isLastGroup={index >= days.length - 1}
          dayClassName={dayClassName}
          layout={layout}
        />
      ))}
    </div>
  )
}
