import { cn } from '@/lib/utils'
import type { CsvImportRow } from './types'
import { rowReadinessSummary } from './rowReadiness'

const RING_SIZE = 14
const RING_STROKE = 1.75
const RING_RADIUS = (RING_SIZE - RING_STROKE) / 2
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS

export function RowStatusRing({
  row,
  className,
  showFraction = true,
}: {
  row: CsvImportRow
  className?: string
  /** Queue/detail default: ring + `done/total`. */
  showFraction?: boolean
}) {
  const { items, done, total, complete } = rowReadinessSummary(row)
  const progress = total === 0 ? 1 : done / total
  const remaining = items.filter((item) => !item.done).map((item) => item.label)
  const title =
    total === 0
      ? 'Status unavailable'
      : complete
        ? `Status: ready (${done}/${total})`
        : `Status: ${done}/${total} ready — remaining: ${remaining.join(', ')}`

  return (
    <span
      className={cn('inline-flex items-center gap-1.5', className)}
      title={title}
      aria-label={title}
    >
      {showFraction ? (
        <span
          className={cn(
            'text-[11px] tabular-nums tracking-tight',
            complete ? 'text-strong' : 'text-muted-foreground'
          )}
        >
          {done}/{total}
        </span>
      ) : null}
      <svg
        width={RING_SIZE}
        height={RING_SIZE}
        viewBox={`0 0 ${RING_SIZE} ${RING_SIZE}`}
        className="shrink-0 -rotate-90"
        aria-hidden
      >
        <circle
          cx={RING_SIZE / 2}
          cy={RING_SIZE / 2}
          r={RING_RADIUS}
          fill="none"
          strokeWidth={RING_STROKE}
          className="stroke-progress-track"
        />
        <circle
          cx={RING_SIZE / 2}
          cy={RING_SIZE / 2}
          r={RING_RADIUS}
          fill="none"
          strokeWidth={RING_STROKE}
          strokeLinecap="round"
          strokeDasharray={RING_CIRCUMFERENCE}
          strokeDashoffset={RING_CIRCUMFERENCE * (1 - progress)}
          className={cn(
            // Confirmations land as a smooth sweep instead of a dashoffset jump.
            'motion-safe:transition-[stroke-dashoffset,stroke] motion-safe:duration-500 motion-safe:ease-out',
            complete ? 'stroke-strong' : done === 0 ? 'stroke-amber-ink' : 'stroke-secondary-text'
          )}
        />
      </svg>
    </span>
  )
}
