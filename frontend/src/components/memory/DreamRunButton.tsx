/**
 * DreamRunButton (PR D)
 *
 * Triggers `POST /admin/memory/dream/run`. The dream pass reads recent
 * conversation history + existing curated rows for `user_id`, then
 * proposes consolidations / supersedes (see
 * `vestry/infrastructure/rag/dream.py`).
 *
 * The button is gated by `dream_enabled` from `/admin/auth/me` so operators
 * in environments where the feature flag is off see it disabled rather
 * than silently 409-ing the route. We optionally pass `force=true` so an
 * operator can override the per-user advisory cooldown when they
 * explicitly want a re-run.
 *
 * The response shape is open (`AdminRunDreamAdminMemoryDreamPost200` =
 * `Record<string, unknown>` from orval), so we narrow at the use site
 * with a small `DreamSummary` type matching the actual server payload in
 * `vestry/presentation/routers/admin.py::admin_run_dream`.
 */

import { Button } from '@/components/ui/Button'
import { useAdminAuth } from '@/contexts/AdminAuthContext'
import { useDreamRun } from '@/hooks/useCuratedMemory'
import { AdminApiError } from '@/lib/adminClient'
import { Sparkles } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

interface DreamSummary {
  status?: string | null
  reason?: string | null
  ops_proposed?: number | null
  ops_applied?: number | null
}

export interface DreamRunButtonProps {
  userId: string | null
  /** Forward `force=true` to bypass the per-user cooldown. */
  force?: boolean
}

function summarize(result: DreamSummary): string {
  const proposed = typeof result.ops_proposed === 'number' ? result.ops_proposed : 0
  const applied = typeof result.ops_applied === 'number' ? result.ops_applied : 0
  if (proposed === 0 && applied === 0) {
    return result.reason
      ? `${result.status ?? 'noop'} — ${result.reason}`
      : 'No consolidation needed.'
  }
  return `${applied}/${proposed} op${proposed === 1 ? '' : 's'} applied.`
}

export function DreamRunButton({ userId, force = false }: DreamRunButtonProps) {
  const { me } = useAdminAuth()
  const dreamEnabled = me?.dream_enabled ?? false
  const dream = useDreamRun()
  const [lastResult, setLastResult] = useState<DreamSummary | null>(null)

  const handleClick = async () => {
    if (!userId) return
    try {
      const raw = await dream.mutateAsync({ user_id: userId, force })
      const result = (raw ?? {}) as DreamSummary
      setLastResult(result)
      toast.success('Dream finished', { description: summarize(result) })
    } catch (err) {
      const message = err instanceof AdminApiError ? err.message : 'Dream run failed.'
      toast.error('Dream failed', { description: message })
    }
  }

  const disabled = !userId || !dreamEnabled || dream.isPending
  const tooltip = !dreamEnabled
    ? 'Dream is disabled by feature flag (VESTRY_DREAM_ENABLED).'
    : !userId
      ? 'Select a user first.'
      : undefined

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
        <Sparkles className="mr-1.5 h-3.5 w-3.5" />
        {dream.isPending ? 'Dreaming…' : force ? 'Run dream (force)' : 'Run dream'}
      </Button>
      {lastResult ? (
        <span className="text-[11px] text-zinc-500" data-testid="dream-run-result">
          Last: {summarize(lastResult)}
        </span>
      ) : null}
    </div>
  )
}
