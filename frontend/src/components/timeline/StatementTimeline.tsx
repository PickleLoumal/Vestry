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
}

/**
 * Shared statement-style day timeline: a quiet day rail, one node per day,
 * compact date header, then caller-owned rows.
 */
export function StatementTimeline({ days, className, dayClassName }: StatementTimelineProps) {
  if (days.length === 0) return null

  return (
    <div
      className={cn('relative', className)}
      style={
        {
          '--timeline-x': '3px',
          '--timeline-node-y': '18px',
        } as CSSProperties
      }
    >
      {days.map((day, index) => {
        const isLastGroup = index >= days.length - 1
        return (
          <section
            key={day.key}
            className={cn('grid grid-cols-[20px_minmax(0,1fr)] gap-2', dayClassName)}
          >
            <div className="relative">
              {!isLastGroup ? (
                <span
                  aria-hidden
                  className="absolute left-[var(--timeline-x)] top-[var(--timeline-node-y)] w-px -translate-x-1/2 bg-zinc-100"
                  style={{ bottom: 'calc(-1 * var(--timeline-node-y))' }}
                />
              ) : null}
              <div className="relative h-9 w-full">
                <span
                  aria-hidden
                  className={cn(
                    'absolute left-[var(--timeline-x)] top-1/2 z-10 size-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full border',
                    day.isToday ? 'border-zinc-900 bg-zinc-900' : 'border-zinc-300 bg-white'
                  )}
                />
              </div>
            </div>

            <div className="min-w-0 pb-7">
              <div className="flex min-h-9 items-center justify-between gap-3">
                <div className="flex min-w-0 items-baseline gap-2">
                  <h3 className="whitespace-nowrap text-[14px] font-normal tracking-tight text-zinc-900 tabular-nums">
                    {day.dateLabel}
                  </h3>
                  <span className="truncate text-[13px] text-zinc-500">{day.weekday}</span>
                  {day.count != null ? (
                    <span className="text-[12px] tabular-nums text-zinc-400">{day.count}</span>
                  ) : null}
                </div>
                {day.summary ? <div className="shrink-0">{day.summary}</div> : null}
              </div>

              {day.children}
            </div>
          </section>
        )
      })}
    </div>
  )
}
