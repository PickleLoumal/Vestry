import { cn } from '@/lib/utils'

export type StatementTimelineState = 'active' | 'inactive' | 'pending'

export function statementTimelineNodeClassName(state?: StatementTimelineState | null): string {
  if (state === 'active') return 'border-vestry-accent bg-vestry-accent'
  if (state === 'pending') return 'border-zinc-300 bg-white'
  return 'border-zinc-400 bg-white'
}

export function statementTimelineSegmentClassName(
  state?: StatementTimelineState | null
): string | null {
  if (state === 'active') return 'bg-vestry-accent'
  if (state === 'inactive') return 'bg-zinc-200'
  return 'border-l border-dashed border-zinc-300'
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
          'absolute left-[var(--timeline-x)] top-1/2 z-10 size-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full border bg-white',
          statementTimelineNodeClassName(nodeState)
        )}
        aria-label={nodeLabel}
      />
    </div>
  )
}
