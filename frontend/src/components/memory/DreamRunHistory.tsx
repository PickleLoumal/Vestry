import { Button } from '@/components/ui/Button'
import type { DreamRunSummary } from '@/hooks/useCuratedMemory'
import { cn } from '@/lib/utils'
import { formatDistanceToNow, parseISO } from 'date-fns'
import { useState } from 'react'
import { DreamOpsList } from './DreamOpsList'

export interface DreamRunHistoryProps {
  runs: DreamRunSummary[]
  selectedRunId: string | null
  isLoading?: boolean
  onSelect: (runId: string) => void
  onMemoryClick?: (memoryId: string) => void
}

function relativeTime(iso: string): string {
  try {
    return formatDistanceToNow(parseISO(iso), { addSuffix: true })
  } catch {
    return iso
  }
}

function runSummary(run: DreamRunSummary): string {
  const phase = run.current_phase ? ` · ${run.current_phase}` : ''
  return `${run.status}${phase}`
}

interface DreamRunHistoryRowProps {
  run: DreamRunSummary
  selected: boolean
  expanded: boolean
  onSelect: (runId: string) => void
  onToggleExpanded: (runId: string) => void
  onMemoryClick?: (memoryId: string) => void
}

function DreamRunHistoryRow({
  run,
  selected,
  expanded,
  onSelect,
  onToggleExpanded,
  onMemoryClick,
}: DreamRunHistoryRowProps) {
  const hasOps = (run.validated_ops ?? []).length > 0

  return (
    <div className="border-t border-zinc-100 pt-3 first:border-t-0" data-testid="dream-history-row">
      <button
        type="button"
        className={cn(
          'flex w-full items-start justify-between gap-3 text-left',
          selected && 'text-zinc-950'
        )}
        onClick={() => onSelect(run.id)}
        data-testid={`dream-history-row-${run.id}`}
      >
        <span className="min-w-0">
          <span className="block text-sm text-zinc-900">{runSummary(run)}</span>
          <span className="mt-1 block font-mono text-[11px] text-zinc-500 tracking-tight">
            {run.id.slice(0, 8)} · {run.trigger}
          </span>
        </span>
        <span className="shrink-0 text-[11px] text-zinc-400">{relativeTime(run.created_at)}</span>
      </button>
      <div className="mt-2 flex items-center justify-between gap-3 text-[11px] text-zinc-500">
        <span className="tabular-nums">
          ops {run.ops_applied}/{run.ops_proposed}
        </span>
        {hasOps ? (
          <Button
            type="button"
            variant="link"
            size="xs"
            className="h-auto px-0 text-[11px] text-zinc-500"
            onClick={() => onToggleExpanded(run.id)}
            data-testid={`dream-history-expand-${run.id}`}
          >
            {expanded ? 'hide ops' : 'show ops'}
          </Button>
        ) : null}
      </div>
      {expanded ? (
        <div className="mt-3 pl-3">
          <DreamOpsList ops={run.validated_ops ?? []} onMemoryClick={onMemoryClick} compact />
        </div>
      ) : null}
    </div>
  )
}

export function DreamRunHistory({
  runs,
  selectedRunId,
  isLoading = false,
  onSelect,
  onMemoryClick,
}: DreamRunHistoryProps) {
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null)
  const toggleExpandedRun = (runId: string) => {
    setExpandedRunId((current) => (current === runId ? null : runId))
  }

  return (
    <section className="space-y-3" data-testid="dream-run-history">
      <div>
        <h3 className="text-sm font-medium text-zinc-900">Recent runs</h3>
        <p className="text-[12px] text-zinc-500">Current user only.</p>
      </div>

      {isLoading ? (
        <div className="space-y-2">
          <div className="h-12 rounded bg-zinc-50" />
          <div className="h-12 rounded bg-zinc-50" />
        </div>
      ) : runs.length === 0 ? (
        <div className="py-3 text-sm text-zinc-500">No Dream runs yet.</div>
      ) : (
        <div className="space-y-3">
          {runs.map((run) => (
            <DreamRunHistoryRow
              key={run.id}
              run={run}
              selected={run.id === selectedRunId}
              expanded={run.id === expandedRunId}
              onSelect={onSelect}
              onToggleExpanded={toggleExpandedRun}
              onMemoryClick={onMemoryClick}
            />
          ))}
        </div>
      )}
    </section>
  )
}
