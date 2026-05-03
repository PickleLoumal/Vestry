/**
 * DreamRunButton (PR D)
 *
 * Triggers `POST /memory/dream/runs`. The dream pass reads recent
 * conversation history + existing curated rows for the signed-in user, then
 * proposes consolidations / supersedes (see
 * `vestry/infrastructure/rag/dream.py`).
 *
 * We optionally pass `force=true` so the user can override the advisory
 * cooldown when they explicitly want a re-run.
 *
 * New observability UI subscribes to the created run, so this component
 * returns the selected run id to its parent instead of waiting for the old
 * synchronous Dream response.
 */

import { Button } from '@/components/ui/Button'
import { type DreamRunSummary, useDreamRunCreate } from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

export interface DreamRunButtonProps {
  userId: string | null
  /** Manual admin runs bypass the per-user advisory cooldown by default. */
  force?: boolean
  onRunCreated?: (run: DreamRunSummary) => void
}

const FORCE_GATE_REASONS = new Set(['too_soon', 'too_few_sessions'])

function summarize(run: DreamRunSummary): string {
  const proposed = run.ops_proposed
  const applied = run.ops_applied
  if (proposed === 0 && applied === 0) {
    return run.gate_detail ? `${run.status} · ${run.gate_detail}` : `${run.status}`
  }
  return `${applied}/${proposed} op${proposed === 1 ? '' : 's'} applied.`
}

function shouldOfferForce(run: DreamRunSummary): boolean {
  if (run.force) return false
  if (run.gate_status !== 'skipped') return false
  return Boolean(run.gate_detail && FORCE_GATE_REASONS.has(run.gate_detail))
}

export function DreamRunButton({ userId, force = true, onRunCreated }: DreamRunButtonProps) {
  const dream = useDreamRunCreate()
  const [lastRun, setLastRun] = useState<DreamRunSummary | null>(null)
  const mountedRef = useRef(false)
  const userIdRef = useRef(userId)
  userIdRef.current = userId

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const handleClick = async (nextForce = force) => {
    if (!userId) return
    const requestUserId = userId
    try {
      const response = await dream.mutateAsync({ force: nextForce })
      if (!mountedRef.current || userIdRef.current !== requestUserId) return
      setLastRun(response.run)
      onRunCreated?.(response.run)
      toast('Dream run started', { description: summarize(response.run) })
    } catch (err) {
      if (!mountedRef.current || userIdRef.current !== requestUserId) return
      const message = err instanceof UserApiError ? err.message : 'Dream run failed.'
      toast.error('Dream failed', { description: message })
    }
  }

  const disabled = !userId || dream.isPending
  const tooltip = !userId ? 'Sign in first.' : undefined

  return (
    <div className="flex flex-col items-end gap-1">
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() => void handleClick()}
        disabled={disabled}
        title={tooltip}
        data-testid="dream-run-button"
      >
        {dream.isPending ? 'starting…' : force ? 'Run dream (force)' : 'Run dream'}
      </Button>
      {lastRun ? (
        <div className="flex flex-wrap items-center justify-end gap-2 text-[11px] text-zinc-500">
          <span data-testid="dream-run-result">Last: {summarize(lastRun)}</span>
          {shouldOfferForce(lastRun) ? (
            <Button
              type="button"
              variant="link"
              size="xs"
              className="h-auto px-0 text-[11px] text-zinc-600"
              onClick={() => void handleClick(true)}
              disabled={disabled}
              data-testid="dream-run-anyway-inline"
            >
              Run anyway
            </Button>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
