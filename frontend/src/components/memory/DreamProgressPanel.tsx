import { Button } from '@/components/ui/Button'
import type { DreamRunEventItem, DreamRunSummary } from '@/hooks/useCuratedMemory'
import { AdminApiError } from '@/lib/adminClient'
import { cn } from '@/lib/utils'
import { formatDistanceToNow, parseISO } from 'date-fns'
import { useEffect, useMemo, useState } from 'react'
import { DreamOpsList } from './DreamOpsList'

export interface DreamProgressPanelProps {
  run: DreamRunSummary | null
  events: DreamRunEventItem[]
  isLoading?: boolean
  error?: unknown
  onCancel?: (runId: string) => void
  onRetry?: (runId: string) => void
  onRunAnyway?: () => void
  onMemoryClick?: (memoryId: string) => void
  cancelPending?: boolean
  retryPending?: boolean
  runAnywayPending?: boolean
}

const ACTIVE_STATUSES = new Set(['queued', 'running'])
const RETRYABLE_STATUSES = new Set(['error', 'failed', 'cancelled'])
const FORCE_GATE_REASONS = new Set(['too_soon', 'too_few_sessions'])

function formatTime(iso?: string | null): string {
  if (!iso) return 'not started'
  try {
    return formatDistanceToNow(parseISO(iso), { addSuffix: true })
  } catch {
    return iso
  }
}

function formatElapsed(startIso?: string | null, endIso?: string | null): string {
  if (!startIso) return '0s'
  const start = Date.parse(startIso)
  const end = endIso ? Date.parse(endIso) : Date.now()
  if (!Number.isFinite(start) || !Number.isFinite(end)) return '0s'
  const seconds = Math.max(0, Math.floor((end - start) / 1000))
  const minutes = Math.floor(seconds / 60)
  const remainder = seconds % 60
  return minutes > 0 ? `${minutes}m ${remainder}s` : `${remainder}s`
}

function statusText(run: DreamRunSummary): string {
  const phase = run.current_phase ? ` · ${run.current_phase}` : ''
  return `${run.status}${phase}`
}

function showRunAnyway(run: DreamRunSummary): boolean {
  if (run.force) return false
  if (run.gate_status !== 'skipped') return false
  return Boolean(run.gate_detail && FORCE_GATE_REASONS.has(run.gate_detail))
}

function usageEntries(usage?: Record<string, unknown>): [string, string][] {
  if (!usage) return []
  return Object.entries(usage)
    .filter(([, value]) => value !== null && value !== undefined && typeof value !== 'object')
    .map(([key, value]) => [key, String(value)])
}

function affectedMemoryIds(run: DreamRunSummary): string[] {
  return Array.from(
    new Set([
      ...(run.deleted_ids ?? []),
      ...(run.superseded_ids ?? []),
      ...(run.rewritten_ids ?? []),
    ])
  )
}

function DreamRunHeader({ run }: { run: DreamRunSummary }) {
  return (
    <div className="space-y-2">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-medium text-zinc-900">Dream run</h2>
          <p className="font-mono text-[11px] text-zinc-500 tracking-tight">{run.id}</p>
        </div>
        <span
          className={cn(
            'text-[12px] tabular-nums text-zinc-600',
            (run.status === 'error' || run.status === 'failed') && 'text-red-800',
            run.status === 'cancelled' && 'text-amber-800'
          )}
          data-testid="dream-run-status"
        >
          {statusText(run)}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-3 text-[12px] text-zinc-500">
        <span>
          elapsed{' '}
          <span className="tabular-nums text-zinc-800" data-testid="dream-run-elapsed">
            {formatElapsed(run.started_at ?? run.created_at, run.completed_at)}
          </span>
        </span>
        <span>
          created <span className="text-zinc-700">{formatTime(run.created_at)}</span>
        </span>
        <span>
          trigger <span className="font-mono text-[11px] tracking-tight">{run.trigger}</span>
        </span>
        <span>
          ops{' '}
          <span className="tabular-nums text-zinc-800">
            {run.ops_applied}/{run.ops_proposed}
          </span>
        </span>
      </div>
    </div>
  )
}

interface DreamRunActionsProps {
  run: DreamRunSummary
  active: boolean
  retryable: boolean
  onCancel?: (runId: string) => void
  onRetry?: (runId: string) => void
  onRunAnyway?: () => void
  cancelPending: boolean
  retryPending: boolean
  runAnywayPending: boolean
}

function DreamRunActions({
  run,
  active,
  retryable,
  onCancel,
  onRetry,
  onRunAnyway,
  cancelPending,
  retryPending,
  runAnywayPending,
}: DreamRunActionsProps) {
  return (
    <div className="flex flex-wrap gap-2">
      {active ? (
        <Button
          type="button"
          variant="destructive"
          size="sm"
          onClick={() => onCancel?.(run.id)}
          disabled={cancelPending || Boolean(run.cancel_requested_at)}
          data-testid="dream-cancel-button"
        >
          {cancelPending ? 'cancelling…' : 'cancel'}
        </Button>
      ) : null}
      {retryable ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => onRetry?.(run.id)}
          disabled={retryPending}
          data-testid="dream-retry-button"
        >
          {retryPending ? 'retrying…' : 'retry'}
        </Button>
      ) : null}
      {showRunAnyway(run) ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onRunAnyway}
          disabled={runAnywayPending}
          data-testid="dream-run-anyway-button"
        >
          {runAnywayPending ? 'starting…' : 'Run anyway'}
        </Button>
      ) : null}
    </div>
  )
}

function DreamGateDetail({ run }: { run: DreamRunSummary }) {
  if (!run.gate_status && !run.gate_detail) return null

  return (
    <div className="space-y-1 text-[12px]" data-testid="dream-gate-detail">
      <div className="text-[11px] font-medium text-zinc-500">gate</div>
      <div className="text-zinc-700">
        {run.gate_status ?? 'checked'}
        {run.gate_detail ? ` · ${run.gate_detail}` : ''}
      </div>
      <div className="text-zinc-500">
        <span className="tabular-nums">{run.sessions_since_last}</span> sessions since last ·{' '}
        <span className="tabular-nums">{run.inventory_size}</span> inventory rows ·{' '}
        <span className="tabular-nums">{run.profile_candidate_count}</span> profile candidates
      </div>
    </div>
  )
}

function DreamTimeline({ events }: { events: DreamRunEventItem[] }) {
  if (events.length === 0) {
    return <div className="text-sm text-zinc-500">Waiting for timeline events.</div>
  }

  return (
    <div className="space-y-3" data-testid="dream-timeline">
      <div className="text-[11px] font-medium text-zinc-500">timeline</div>
      <ol className="space-y-0">
        {events.map((event) => (
          <li key={event.seq} className="flex gap-0">
            <div className="relative flex w-4 shrink-0 flex-col items-center">
              <div className="z-10 mt-1.5 h-1 w-1 rounded-full bg-zinc-300 ring-8 ring-white" />
              <div className="absolute bottom-0 left-1/2 top-0 w-px -translate-x-1/2 bg-zinc-200" />
            </div>
            <div className="min-w-0 flex-1 pb-4 pl-4 text-[12px]">
              <div className="flex items-baseline justify-between gap-3">
                <span className="font-mono text-[11px] text-zinc-700 tracking-tight">
                  {event.event}
                </span>
                <span className="shrink-0 tabular-nums text-zinc-400">#{event.seq}</span>
              </div>
              <div className="mt-1 text-zinc-600">{event.message}</div>
              {event.phase ? <div className="mt-1 text-zinc-400">{event.phase}</div> : null}
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

function DreamUsage({ usage }: { usage: [string, string][] }) {
  if (usage.length === 0) return null

  return (
    <div className="space-y-2" data-testid="dream-usage">
      <div className="text-[11px] font-medium text-zinc-500">usage</div>
      <div className="grid grid-cols-2 gap-2 text-[12px]">
        {usage.map(([key, value]) => (
          <div key={key} className="flex justify-between gap-2">
            <span className="truncate text-zinc-500">{key}</span>
            <span className="tabular-nums text-zinc-800">{value}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

function DreamAffectedMemories({
  memoryIds,
  onMemoryClick,
}: {
  memoryIds: string[]
  onMemoryClick?: (memoryId: string) => void
}) {
  if (memoryIds.length === 0) return null

  return (
    <div className="space-y-2" data-testid="dream-affected-memories">
      <div className="text-[11px] font-medium text-zinc-500">affected memories</div>
      <div className="flex flex-wrap gap-2">
        {memoryIds.map((id) => (
          <Button
            key={id}
            type="button"
            variant="link"
            size="xs"
            className="h-auto px-0 font-mono text-[11px] text-zinc-600 tracking-tight"
            onClick={() => onMemoryClick?.(id)}
            data-testid={`dream-affected-memory-${id}`}
          >
            {id.slice(0, 8)}
          </Button>
        ))}
      </div>
    </div>
  )
}

export function DreamProgressPanel({
  run,
  events,
  isLoading = false,
  error,
  onCancel,
  onRetry,
  onRunAnyway,
  onMemoryClick,
  cancelPending = false,
  retryPending = false,
  runAnywayPending = false,
}: DreamProgressPanelProps) {
  const [, setTick] = useState(0)

  useEffect(() => {
    if (!run || !ACTIVE_STATUSES.has(run.status)) return undefined
    const timer = window.setInterval(() => setTick((value) => value + 1), 1000)
    return () => window.clearInterval(timer)
  }, [run])

  const usage = useMemo(() => usageEntries(run?.usage), [run?.usage])
  const memoryIds = useMemo(() => (run ? affectedMemoryIds(run) : []), [run])

  if (isLoading) {
    return (
      <section className="space-y-3" data-testid="dream-progress-panel">
        <div className="h-4 w-32 rounded bg-zinc-100" />
        <div className="h-20 rounded bg-zinc-50" />
      </section>
    )
  }

  if (error) {
    return (
      <section className="text-sm text-red-800" data-testid="dream-progress-panel">
        {error instanceof AdminApiError ? error.message : 'Failed to load Dream run.'}
      </section>
    )
  }

  if (!run) {
    return (
      <section className="space-y-2" data-testid="dream-progress-panel">
        <h2 className="text-sm font-medium text-zinc-900">Dream inspector</h2>
        <p className="text-sm text-zinc-500">Start a Dream run or select one from history.</p>
      </section>
    )
  }

  const active = ACTIVE_STATUSES.has(run.status)
  const retryable = RETRYABLE_STATUSES.has(run.status)

  return (
    <section className="space-y-5" data-testid="dream-progress-panel">
      <DreamRunHeader run={run} />
      <DreamRunActions
        run={run}
        active={active}
        retryable={retryable}
        onCancel={onCancel}
        onRetry={onRetry}
        onRunAnyway={onRunAnyway}
        cancelPending={cancelPending}
        retryPending={retryPending}
        runAnywayPending={runAnywayPending}
      />
      <DreamGateDetail run={run} />
      <DreamTimeline events={events} />

      {run.error ? (
        <div className="text-[12px] text-red-800" data-testid="dream-run-error">
          {run.error}
        </div>
      ) : null}

      <DreamUsage usage={usage} />
      <DreamAffectedMemories memoryIds={memoryIds} onMemoryClick={onMemoryClick} />

      <div className="space-y-2">
        <div className="text-[11px] font-medium text-zinc-500">validated ops</div>
        <DreamOpsList ops={run.validated_ops ?? []} onMemoryClick={onMemoryClick} compact />
      </div>
    </section>
  )
}
