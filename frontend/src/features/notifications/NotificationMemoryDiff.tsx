import { Link, useNavigate } from 'react-router'
import { HugeiconsIcon } from '@hugeicons/react'
import { ArrowUpRight01Icon } from '@/components/common/sharpArrowIcons'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { MemoryTopicActivity, memoryTopicHistoryOptions } from './MemoryTopicActivity'
import { useEffect, useState } from 'react'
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
import { MemoryUpdateSidebar, memoryChangeAnchor } from './MemoryUpdateSidebar'

import { MemoryTopicBody } from '@/components/memory/MemoryTopicView'
import {
  MemoryRevisionSourceDialog,
  type SelectedMemoryReference,
} from './MemoryRevisionSourceDialog'

type NotificationMemoryDiffProps = {
  notificationId: number
  revisionKey?: string
  topicId?: string
  title?: string
  occurredAt?: string
}

function NotificationMemoryDiffContent({
  notificationId,
  revisionKey,
  topicId,
  title,
  occurredAt,
}: NotificationMemoryDiffProps) {
  const navigate = useNavigate()
  const [selected, setSelected] = useState<SelectedMemoryReference | null>(null)
  useEffect(() => setSelected(null), [notificationId, revisionKey])
  const timezone = useProfileTimezone()
  const { me } = useUserAuth()
  const queryClient = useQueryClient()
  useEffect(() => {
    if (me?.authenticated && topicId) {
      void queryClient.prefetchInfiniteQuery(memoryTopicHistoryOptions(me.id, topicId))
    }
  }, [me?.authenticated, me?.id, topicId, queryClient])
  const query = useQuery({
    queryKey: ['notifications', me?.id, 'memory-changes', notificationId, revisionKey],
    queryFn: async ({ signal }) => {
      const changes = await customFetch<WikiTopicChange[]>(
        `/notifications/${notificationId}/memory-changes`,
        {},
        signal
      )
      return changes.map((change) => {
        const fileDiff = getSingularPatch(change.diff)
        fileDiff.cacheKey = JSON.stringify([
          'memory-notification',
          me?.id,
          notificationId,
          revisionKey,
          change.id,
        ])
        return { change, fileDiff }
      })
    },
    enabled: Boolean(me?.authenticated && me.id),
    staleTime: Number.POSITIVE_INFINITY,
  })
  const files = query.data ?? []

  if (query.isPending) return <span hidden data-notification-detail-loading />
  if (query.isError)
    return (
      <div role="alert" className="mt-8 flex items-center gap-3 text-sm text-muted-foreground">
        <span>Could not load changes.</span>
        <Button variant="ghost" size="sm" onClick={() => query.refetch()}>
          Retry
        </Button>
      </div>
    )
  const target =
    files.length === 1 && files[0].change.kind !== 'deleted'
      ? `/memory?topic=${encodeURIComponent(files[0].change.id)}`
      : '/memory'
  return (
    <>
      {title && (
        <h1 className="text-xl font-medium tracking-[-0.03em] text-black dark:text-white">
          <Link
            to={target}
            className="-mx-2 -my-1 inline-flex max-w-full items-center gap-2 rounded-xl px-2 py-1 no-underline transition-colors hover:bg-muted hover:no-underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
          >
            <span>{title}</span>
            <HugeiconsIcon
              icon={ArrowUpRight01Icon}
              size={20}
              strokeWidth={1.6}
              className="shrink-0 text-muted-foreground"
              aria-hidden
            />
          </Link>
        </h1>
      )}
      {occurredAt && (
        <time dateTime={occurredAt} className="mt-3 block text-xs text-muted-foreground">
          {new Date(occurredAt).toLocaleString(undefined, {
            timeZone: timezone,
            dateStyle: 'medium',
            timeStyle: 'short',
          })}
        </time>
      )}
      <div className="mt-8 grid grid-cols-1 items-start gap-10 lg:grid-cols-[minmax(0,1fr)_17rem] lg:gap-12">
        <div className="min-w-0 space-y-4">
          {files.map(({ change, fileDiff }) => (
            <div key={change.id} id={memoryChangeAnchor(change.id)} className="scroll-mt-8">
              {(change.body_after != null || change.body_before != null) && (
                <div className="mb-8">
                  <MemoryTopicBody
                    className="max-w-none"
                    page={{
                      body: change.body_after ?? '',
                      title: change.title,
                      sources: change.sources_after ?? [],
                    }}
                    previousBody={change.body_before ?? ''}
                    previousSources={change.sources_before ?? []}
                    pages={files.map(({ change: topic }) => topic)}
                    onOpenTopic={(id) => navigate(`/memory?topic=${encodeURIComponent(id)}`)}
                    onOpenSource={(source) =>
                      setSelected({
                        topicId: change.id,
                        source: {
                          ...source,
                          citation: (change.sources_after ?? []).indexOf(source) + 1,
                        },
                      })
                    }
                  />
                </div>
              )}
              <MemoryTopicDiff
                key={`${notificationId}:${revisionKey}:${change.id}`}
                change={change}
                fileDiff={fileDiff}
                expanded
                collapsible
              />
              <MemoryTopicActivity topicId={change.id} />
            </div>
          ))}
          {files.length === 0 && <p className="text-sm text-muted-foreground">No changes</p>}
        </div>
        <MemoryUpdateSidebar
          key={`${notificationId}:${revisionKey}`}
          notificationId={notificationId}
          revisionKey={revisionKey}
          userId={me?.id ?? ''}
          files={files}
        />
      </div>
      <MemoryRevisionSourceDialog
        notificationId={notificationId}
        revisionKey={revisionKey}
        userId={me?.id ?? ''}
        selected={selected}
        onClose={() => setSelected(null)}
      />
    </>
  )
}

export function NotificationMemoryDiff(props: NotificationMemoryDiffProps) {
  return (
    <WorkerPoolContextProvider
      poolOptions={MEMORY_DIFF_WORKER_POOL_OPTIONS}
      highlighterOptions={MEMORY_DIFF_HIGHLIGHTER_OPTIONS}
    >
      <NotificationMemoryDiffContent {...props} />
    </WorkerPoolContextProvider>
  )
}
