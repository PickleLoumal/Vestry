import { MemoryTopicActivity, memoryTopicHistoryOptions } from './MemoryTopicActivity'
import { useEffect } from 'react'
import { WorkerPoolContextProvider } from '@pierre/diffs/react'
import {
  MEMORY_DIFF_WORKER_POOL_OPTIONS,
  MEMORY_DIFF_HIGHLIGHTER_OPTIONS,
} from '@/components/memory/memoryDiffWorkers'
import { getSingularPatch } from '@pierre/diffs'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { MemoryTopicDiff } from '@/components/memory/MemoryTopicDiff'
import { Button } from '@/components/ui/Button'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { customFetch } from '@/shared/api'
import type { WikiTopicChange } from '@/shared/api/generated/model'

function NotificationMemoryDiffContent({
  notificationId,
  topicId,
}: { notificationId: number; topicId?: string }) {
  const { me } = useUserAuth()
  const queryClient = useQueryClient()
  useEffect(() => {
    if (me?.authenticated && topicId) {
      void queryClient.prefetchInfiniteQuery(memoryTopicHistoryOptions(me.id, topicId))
    }
  }, [me?.authenticated, me?.id, topicId, queryClient])
  const query = useQuery({
    queryKey: ['notifications', me?.id, 'memory-changes', notificationId],
    queryFn: async ({ signal }) => {
      const changes = await customFetch<WikiTopicChange[]>(
        `/notifications/${notificationId}/memory-changes`,
        {},
        signal
      )
      return changes.map((change) => {
        const fileDiff = getSingularPatch(change.diff)
        fileDiff.cacheKey = JSON.stringify(['memory-notification', me?.id, notificationId, change.id])
        return { change, fileDiff }
      })
    },
    enabled: Boolean(me?.authenticated && me.id),
    staleTime: Number.POSITIVE_INFINITY,
  })
  const files = query.data ?? []

  if (query.isPending)
    return (
      <span hidden data-notification-detail-loading />
    )
  if (query.isError)
    return (
      <div role="alert" className="mt-8 flex items-center gap-3 text-sm text-muted-foreground">
        <span>Could not load changes.</span>
        <Button variant="ghost" size="sm" onClick={() => query.refetch()}>
          Retry
        </Button>
      </div>
    )
  return (
    <div className="mt-8 space-y-4">
      {files.map(({ change, fileDiff }) => (
        <div key={change.id}>
          <MemoryTopicDiff change={change} fileDiff={fileDiff} expanded waitForRender />
          <MemoryTopicActivity topicId={change.id} />
        </div>
      ))}
      {files.length === 0 && <p className="text-sm text-muted-foreground">No changes</p>}
    </div>
  )
}

export function NotificationMemoryDiff(props: { notificationId: number; topicId?: string }) {
  return (
    <WorkerPoolContextProvider
      poolOptions={MEMORY_DIFF_WORKER_POOL_OPTIONS}
      highlighterOptions={MEMORY_DIFF_HIGHLIGHTER_OPTIONS}
    >
      <NotificationMemoryDiffContent {...props} />
    </WorkerPoolContextProvider>
  )
}
