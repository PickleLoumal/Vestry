import { formatDistanceToNowStrict } from 'date-fns'
import { infiniteQueryOptions, useInfiniteQuery } from '@tanstack/react-query'
import { PencilEdit01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { toast } from 'sonner'
import { copyTextToClipboard } from '@/pages/ChatPage/clipboard'
import { Button } from '@/components/ui/Button'
import { Tooltip, TooltipTrigger, TooltipContent } from '@/components/ui/tooltip'
import { vestrySelectionMenuShellClassName } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { customFetch } from '@/shared/api'
import type { MemoryTopicHistory } from '@/shared/api/generated/model/memoryTopicHistory'

// Use the rounded pencil silhouette without the edit icon's separate underline.
const activityPencilIcon = PencilEdit01Icon.slice(0, 1)

export function memoryTopicHistoryOptions(userId: string | undefined, topicId: string) {
  return infiniteQueryOptions({
    queryKey: ['memory', userId, 'topic-history', topicId],
    initialPageParam: { offset: 0, head: null as string | null },
    queryFn: ({ pageParam, signal }) => {
      const params = new URLSearchParams({
        page_id: topicId,
        offset: String(pageParam.offset),
        limit: '30',
      })
      if (pageParam.head) params.set('head', pageParam.head)
      return customFetch<MemoryTopicHistory>(`/memory/topic-history?${params}`, {}, signal)
    },
    getNextPageParam: (page) =>
      page.next_offset == null ? undefined : { offset: page.next_offset, head: page.head },
    enabled: Boolean(userId),
    staleTime: 30_000,
  })
}

export function MemoryTopicActivity({ topicId }: { topicId: string }) {
  const { me } = useUserAuth()
  const timezone = useProfileTimezone()
  const history = useInfiniteQuery(
    memoryTopicHistoryOptions(me?.authenticated ? me.id : undefined, topicId)
  )
  const items = history.data?.pages.flatMap((page) => page.items) ?? []
  return (
    <section className="mt-8 border-t border-border-soft pt-6" aria-label="Memory activity">
      <h2 className="mb-5 text-sm font-medium text-foreground">Activity</h2>
      {history.isPending && (
        <span hidden data-notification-detail-loading />
      )}
      <ol>
        {items.map((item) => (
          <li key={item.commit} className="group flex gap-3 text-[13px] text-muted-foreground">
            <div className="flex w-5 shrink-0 flex-col items-center">
              <HugeiconsIcon
                icon={activityPencilIcon}
                size={16}
                className="my-1 shrink-0"
                strokeWidth={1.6}
                aria-hidden
              />
              <span className="my-1 w-px flex-1 bg-border group-last:hidden" aria-hidden />
            </div>
            <div className="min-w-0 pb-5 pt-0.5 group-last:pb-0">
              <Tooltip interactive>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    className="-mx-2 -my-1 rounded-[8px] px-2 py-1 text-left transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
                  >
                    {item.message}
                  </button>
                </TooltipTrigger>
                <TooltipContent
                  side="bottom"
                  align="start"
                  className={cn(
                    vestrySelectionMenuShellClassName,
                    'w-80 max-w-[calc(100vw-2rem)] overflow-hidden whitespace-normal !p-0'
                  )}
                >
                  <span className="block px-3 py-2">
                    <span className="flex items-center gap-2">
                      <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-muted">
                        <img src="/vestry-icon.png" alt="" draggable={false} className="size-5 object-contain" />
                      </span>
                      <span className="text-xs font-medium text-foreground">Vestry</span>
                      <time
                        className="text-xs text-muted-foreground"
                        dateTime={new Date(item.occurred_at * 1000).toISOString()}
                      >
                        {formatDistanceToNowStrict(new Date(item.occurred_at * 1000), {
                          addSuffix: true,
                        })}
                      </time>
                    </span>
                    <span className="mt-2 block text-xs leading-relaxed text-secondary-text">
                      {(item.changes?.length ? item.changes : [item.message]).map((change, index) => (
                        <span key={`${index}:${change}`} className="block">{change}</span>
                      ))}
                    </span>
                  </span>
                  <span className="flex items-center gap-2 border-t border-border-soft px-3 py-2 text-xs text-muted-foreground">
                    <span>1 file changed</span>
                    <span className="text-emerald-ink">+{item.additions}</span>
                    <span className="text-red-ink">−{item.deletions}</span>
                    <button
                      type="button"
                      className="ml-auto rounded px-1 py-0.5 font-mono text-[11px] transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
                      aria-label="Copy commit hash"
                      title={item.commit}
                      onClick={async () => {
                        try {
                          await copyTextToClipboard(item.commit)
                          toast.success('Version copied')
                        } catch {
                          toast.error('Could not copy version')
                        }
                      }}
                    >
                      {item.commit.slice(0, 7)}
                    </button>
                  </span>
                </TooltipContent>
              </Tooltip>
              <span className="ml-2 inline-flex gap-2 tabular-nums">
                <span className="text-emerald-ink" aria-label={`${item.additions} lines added`}>
                  +{item.additions}
                </span>
                <span className="text-red-ink" aria-label={`${item.deletions} lines deleted`}>
                  −{item.deletions}
                </span>
              </span>
              <span className="ml-2 text-subtle">
                ·{' '}
                <time
                  className="transition-colors duration-150 hover:text-foreground motion-reduce:transition-none"
                  dateTime={new Date(item.occurred_at * 1000).toISOString()}
                  title={new Date(item.occurred_at * 1000).toLocaleString(undefined, {
                    timeZone: timezone,
                    dateStyle: 'medium',
                    timeStyle: 'short',
                  })}
                >
                  {formatDistanceToNowStrict(new Date(item.occurred_at * 1000), {
                    addSuffix: true,
                  })}
                </time>
              </span>
            </div>
          </li>
        ))}
      </ol>
      {!history.isPending && !history.isError && items.length === 0 && (
        <p className="text-[13px] text-muted-foreground">No activity</p>
      )}
      {history.isError ? (
        <div className="mt-4 flex items-center gap-2 text-[13px] text-muted-foreground">
          <span>Could not load activity</span>
          <Button
            size="xs"
            variant="ghost"
            onClick={() =>
              void (history.isFetchNextPageError ? history.fetchNextPage() : history.refetch())
            }
          >
            Retry
          </Button>
        </div>
      ) : (
        history.hasNextPage && (
          <Button
            size="xs"
            variant="ghost"
            className="mt-4 ml-8"
            disabled={history.isFetching}
            onClick={() => void history.fetchNextPage()}
          >

            Load more
          </Button>
        )
      )}
    </section>
  )
}
