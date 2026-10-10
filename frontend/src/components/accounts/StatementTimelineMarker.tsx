import { cn } from '@/lib/utils'

export type StatementTimelineState = 'active' | 'inactive' | 'pending'

export function statementTimelineNodeClassName(state?: StatementTimelineState | null): string {
  if (state === 'active') return 'border-vestry-accent bg-vestry-accent'
  if (state === 'pending') return 'border-border-strong bg-background'
  return 'border-subtle bg-background'
}

export function statementTimelineSegmentClassName(
  state?: StatementTimelineState | null
): string | null {
  if (state === 'active') return 'bg-vestry-accent'
  if (state === 'inactive') return 'bg-surface-pressed'
  return 'border-l border-dashed border-border-strong'
}

export function StatementTimelineMarker({
  nodeState,
  segmentState,
  showSegment = true,
  segmentStyle,
  nodeLabel,
  className,
}: {
  nodeState?: StatementTimelineState | null
  segmentState?: StatementTimelineState | null
  showSegment?: boolean
  segmentStyle?: React.CSSProperties
  nodeLabel?: string
  className?: string
}) {
  const segmentClassName = showSegment ? statementTimelineSegmentClassName(segmentState) : null

  return (
    <div className={cn('relative h-9 w-full', className)}>
      {segmentClassName ? (
        <span
          aria-hidden
          className={cn(
            'absolute left-[var(--timeline-x)] top-[var(--timeline-node-y)] w-px -translate-x-1/2',
            segmentClassName
          )}
          style={segmentStyle}
        />
      ) : null}
      <span
        className={cn(
          'absolute left-[var(--timeline-x)] top-1/2 z-10 size-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full border bg-background',
          statementTimelineNodeClassName(nodeState)
        )}
        aria-label={nodeLabel}
      />
    </div>
  )
}
