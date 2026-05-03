import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import { useState } from 'react'

export interface DreamOpsListProps {
  ops?: Record<string, unknown>[] | null
  onMemoryClick?: (memoryId: string) => void
  compact?: boolean
}

function textField(op: Record<string, unknown>, keys: string[]): string | null {
  for (const key of keys) {
    const value = op[key]
    if (typeof value === 'string' && value.trim()) return value
  }
  return null
}

function numberField(op: Record<string, unknown>, keys: string[]): number | null {
  for (const key of keys) {
    const value = op[key]
    if (typeof value === 'number' && Number.isFinite(value)) return value
  }
  return null
}

function formatScore(value: number): string {
  return value.toFixed(2)
}

function stringArrayField(op: Record<string, unknown>, keys: string[]): string[] {
  for (const key of keys) {
    const value = op[key]
    if (Array.isArray(value)) {
      return value.filter((item): item is string => typeof item === 'string' && item.length > 0)
    }
  }
  return []
}

function summarizeOp(op: Record<string, unknown>) {
  const action = textField(op, ['op', 'operation', 'type', 'action']) ?? 'memory op'
  const title = textField(op, ['proposed_title', 'title', 'new_title']) ?? 'untitled'
  const reason = textField(op, ['reason', 'rationale', 'summary'])
  const targetId = textField(op, ['target_id', 'memory_id', 'id'])
  const affectedIds = Array.from(
    new Set([targetId, ...stringArrayField(op, ['affected_ids', 'memory_ids'])].filter(Boolean))
  ) as string[]
  const confidence = numberField(op, ['confidence'])
  const body = textField(op, ['proposed_body', 'body', 'new_body'])
  return { action, title, reason, affectedIds, confidence, body }
}

export function DreamOpsList({ ops, onMemoryClick, compact = false }: DreamOpsListProps) {
  const [expanded, setExpanded] = useState<Set<number>>(() => new Set())
  const rows = ops ?? []

  if (rows.length === 0) {
    return (
      <div className="py-4 text-sm text-zinc-500" data-testid="dream-ops-empty">
        No validated ops yet.
      </div>
    )
  }

  return (
    <div className={cn('space-y-3', compact && 'space-y-2')} data-testid="dream-ops-list">
      {rows.map((op, index) => {
        const summary = summarizeOp(op)
        const isExpanded = expanded.has(index)
        return (
          <div
            key={`${summary.action}-${summary.title}-${index}`}
            className="border-t border-zinc-100 pt-3 first:border-t-0 first:pt-0"
            data-testid="dream-op-row"
          >
            <button
              type="button"
              className="flex w-full items-start justify-between gap-3 text-left"
              onClick={() => {
                setExpanded((current) => {
                  const next = new Set(current)
                  if (next.has(index)) next.delete(index)
                  else next.add(index)
                  return next
                })
              }}
              aria-expanded={isExpanded}
            >
              <span className="min-w-0">
                <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                  {summary.action}
                </span>
                <span className="ml-2 text-sm text-zinc-900">{summary.title}</span>
                {summary.reason ? (
                  <span className="mt-1 block text-[12px] text-zinc-500">{summary.reason}</span>
                ) : null}
              </span>
              <span className="shrink-0 text-[11px] text-zinc-400">
                {isExpanded ? 'hide' : 'show'}
              </span>
            </button>

            {isExpanded ? (
              <div className="mt-3 space-y-3 text-[12px] text-zinc-600">
                {summary.body ? (
                  <div>
                    <div className="mb-1 text-[11px] font-medium text-zinc-500">proposed body</div>
                    <div className="whitespace-pre-wrap rounded-md border border-zinc-100 p-3 text-zinc-700">
                      {summary.body}
                    </div>
                  </div>
                ) : null}
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  {summary.confidence !== null ? (
                    <span className="tabular-nums">
                      confidence {formatScore(summary.confidence)}
                    </span>
                  ) : null}
                  {summary.affectedIds.map((id) => (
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
            ) : null}
          </div>
        )
      })}
    </div>
  )
}
