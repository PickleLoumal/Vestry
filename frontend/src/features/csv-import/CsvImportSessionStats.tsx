import type { CsvImportSession } from './types'

function toReviewCount(session: CsvImportSession): number {
  if (typeof session.counts.to_review === 'number') {
    return Math.max(0, session.counts.to_review)
  }
  // Legacy sessions without Status-based to_review.
  return Math.max(0, session.counts.total - session.counts.included - session.counts.excluded)
}

/** Compact import counts for the workspace header actions slot. */
export function CsvImportSessionStats({ session }: { session: CsvImportSession }) {
  const pendingCount = toReviewCount(session)
  const stats: [string, number, boolean][] = [
    ['To review', pendingCount, pendingCount > 0],
    ['Included', session.counts.included, false],
    ['Excluded', session.counts.excluded, false],
    ['Duplicates', session.counts.duplicates, false],
  ]

  return (
    <dl
      aria-label="Import counts"
      className="electron-no-drag flex items-center gap-5 text-[11px] leading-none"
    >
      {stats.map(([label, value, attention]) => (
        <div key={label} className="flex items-baseline gap-1.5">
          <dt className="flex items-center gap-1.5 text-muted-foreground">
            {attention ? (
              <span className="size-1.5 rounded-full bg-amber-500" aria-hidden />
            ) : null}
            {label}
          </dt>
          <dd className="font-medium tabular-nums text-foreground">{value.toLocaleString()}</dd>
        </div>
      ))}
    </dl>
  )
}
