import { Button } from '@/components/ui/Button'
import {
  type DreamRunEventItem,
  type DreamRunSummary,
  subscribeDreamRunEvents,
  useActiveDreamRun,
  useDreamRunCancel,
  useDreamRunCreate,
  useDreamRunStatus,
  useDreamRuns,
} from '@/hooks/useCuratedMemory'
import { AdminApiError } from '@/lib/adminClient'
import { useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { DreamProfileSignalsPanel } from './DreamProfileSignalsPanel'
import { DreamProgressPanel } from './DreamProgressPanel'
import { DreamRunHistory } from './DreamRunHistory'

export interface DreamInspectorProps {
  userId: string | null
  selectedRunId: string | null
  onSelectedRunIdChange: (runId: string | null) => void
  onMemoryClick?: (memoryId: string) => void
  className?: string
}

const ACTIVE_STATUSES = new Set(['queued', 'running'])

function isActive(run: DreamRunSummary | null | undefined): boolean {
  return Boolean(run && ACTIVE_STATUSES.has(run.status))
}

function mutationErrorMessage(error: unknown, fallback: string): string {
  return error instanceof AdminApiError ? error.message : fallback
}

export function DreamInspector({
  userId,
  selectedRunId,
  onSelectedRunIdChange,
  onMemoryClick,
  className,
}: DreamInspectorProps) {
  const [events, setEvents] = useState<DreamRunEventItem[]>([])
  const latestSeqRef = useRef(0)
  const mountedRef = useRef(false)
  const contextRef = useRef({ userId, selectedRunId })
  contextRef.current = { userId, selectedRunId }
  const activeRun = useActiveDreamRun(userId)
  const history = useDreamRuns({ user_id: userId, limit: 12 }, { enabled: Boolean(userId) })
  const status = useDreamRunStatus(selectedRunId, {
    enabled: Boolean(selectedRunId),
    refetchInterval: isActive(history.data?.runs.find((run) => run.id === selectedRunId))
      ? 3_000
      : false,
  })
  const createRun = useDreamRunCreate()
  const cancelRun = useDreamRunCancel()
  const refetchRefs = useRef({
    status: status.refetch,
    history: history.refetch,
    activeRun: activeRun.refetch,
  })

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  useEffect(() => {
    refetchRefs.current = {
      status: status.refetch,
      history: history.refetch,
      activeRun: activeRun.refetch,
    }
  }, [activeRun.refetch, history.refetch, status.refetch])

  useEffect(() => {
    if (selectedRunId === null) {
      latestSeqRef.current = 0
      setEvents([])
      return
    }
    latestSeqRef.current = 0
    setEvents([])
  }, [selectedRunId])

  useEffect(() => {
    if (!activeRun.data?.id) return
    if (!selectedRunId) {
      onSelectedRunIdChange(activeRun.data.id)
    }
  }, [activeRun.data?.id, onSelectedRunIdChange, selectedRunId])

  const selectedFromHistory = useMemo(
    () => history.data?.runs.find((run) => run.id === selectedRunId) ?? activeRun.data ?? null,
    [activeRun.data, history.data?.runs, selectedRunId]
  )
  const selectedRun = status.data?.run ?? selectedFromHistory
  const selectedIsActive = isActive(selectedRun)

  useEffect(() => {
    if (!selectedRunId || !selectedIsActive) return undefined
    const subscription = subscribeDreamRunEvents(
      selectedRunId,
      {
        onEvent: (event) => {
          latestSeqRef.current = Math.max(latestSeqRef.current, event.seq)
          setEvents((current) => {
            if (current.some((item) => item.seq === event.seq)) return current
            return [...current, event].sort((a, b) => a.seq - b.seq)
          })
        },
        onTerminal: () => {
          void refetchRefs.current.status()
          void refetchRefs.current.history()
          void refetchRefs.current.activeRun()
        },
      },
      { afterSeq: latestSeqRef.current || undefined }
    )
    subscription.done.catch((error: unknown) => {
      if (error instanceof DOMException && error.name === 'AbortError') return
      // SSE is advisory; polling/status queries remain the source of truth.
      console.warn('Dream event stream failed', error)
    })
    return () => subscription.abort()
  }, [selectedIsActive, selectedRunId])

  const runHistory = history.data?.runs ?? []

  const handleRetry = async (runId: string) => {
    if (!userId) return
    const requestUserId = userId
    const requestSelectedRunId = selectedRunId
    try {
      const response = await createRun.mutateAsync({
        user_id: requestUserId,
        retry_of_run_id: runId,
      })
      const currentSelectedRunId = contextRef.current.selectedRunId
      if (
        !mountedRef.current ||
        contextRef.current.userId !== requestUserId ||
        (requestSelectedRunId !== null && currentSelectedRunId !== requestSelectedRunId)
      ) {
        return
      }
      onSelectedRunIdChange(response.run.id)
      toast('Dream retry started')
    } catch (error) {
      if (!mountedRef.current || contextRef.current.userId !== requestUserId) return
      toast.error('Dream retry failed', {
        description: mutationErrorMessage(error, 'Failed to retry Dream run.'),
      })
    }
  }

  const handleRunAnyway = async () => {
    if (!userId) return
    const requestUserId = userId
    try {
      const response = await createRun.mutateAsync({ user_id: requestUserId, force: true })
      if (!mountedRef.current || contextRef.current.userId !== requestUserId) return
      onSelectedRunIdChange(response.run.id)
      toast('Dream run started')
    } catch (error) {
      if (!mountedRef.current || contextRef.current.userId !== requestUserId) return
      toast.error('Dream run failed', {
        description: mutationErrorMessage(error, 'Failed to start Dream run.'),
      })
    }
  }

  const handleCancel = async (runId: string) => {
    const requestUserId = userId
    const requestSelectedRunId = selectedRunId
    try {
      const response = await cancelRun.mutateAsync({ runId, reason: 'operator_cancelled' })
      const currentSelectedRunId = contextRef.current.selectedRunId
      if (
        !mountedRef.current ||
        contextRef.current.userId !== requestUserId ||
        (requestSelectedRunId !== null && currentSelectedRunId !== requestSelectedRunId)
      ) {
        return
      }
      onSelectedRunIdChange(response.run.id)
      toast('Dream cancellation requested')
    } catch (error) {
      if (!mountedRef.current || contextRef.current.userId !== requestUserId) return
      toast.error('Dream cancel failed', {
        description: mutationErrorMessage(error, 'Failed to cancel Dream run.'),
      })
    }
  }

  if (!userId) {
    return (
      <aside className={className} data-testid="dream-inspector">
        <div className="space-y-2 rounded-lg border border-zinc-200 bg-white p-4">
          <h2 className="text-sm font-medium text-zinc-900">Dream inspector</h2>
          <p className="text-sm text-zinc-500">Select a user to inspect Dream runs.</p>
        </div>
      </aside>
    )
  }

  return (
    <aside className={className} data-testid="dream-inspector">
      <div className="space-y-6 rounded-lg border border-zinc-200 bg-white p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-medium text-zinc-900">Dream inspector</h2>
            <p className="text-[12px] text-zinc-500">Live run state, history, and memory ops.</p>
          </div>
          {activeRun.data ? (
            <Button
              type="button"
              variant="link"
              size="xs"
              className="h-auto px-0 text-[11px] text-zinc-500"
              onClick={() => onSelectedRunIdChange(activeRun.data?.id ?? null)}
            >
              active
            </Button>
          ) : null}
        </div>

        <DreamProgressPanel
          run={selectedRun}
          events={events}
          isLoading={status.isLoading && Boolean(selectedRunId)}
          error={status.error}
          onCancel={handleCancel}
          onRetry={handleRetry}
          onRunAnyway={handleRunAnyway}
          onMemoryClick={onMemoryClick}
          cancelPending={cancelRun.isPending}
          retryPending={createRun.isPending}
          runAnywayPending={createRun.isPending}
        />

        <DreamRunHistory
          runs={runHistory}
          selectedRunId={selectedRunId}
          isLoading={history.isLoading}
          onSelect={onSelectedRunIdChange}
          onMemoryClick={onMemoryClick}
        />

        <DreamProfileSignalsPanel userId={userId} />
      </div>
    </aside>
  )
}
