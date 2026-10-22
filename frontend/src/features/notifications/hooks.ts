import { useUserAuth } from '@/contexts/UserAuthContext'
import { customFetch } from '@/shared/api'
import type {
  NotificationPage,
  NotificationReadResult,
  NotificationReadUpdate,
  NotificationStateUpdate,
} from '@/shared/api/generated/model'
import {
  type InfiniteData,
  type InvalidateOptions,
  type QueryClient,
  type QueryFilters,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { useEffect } from 'react'

export type NotificationCategory =
  | 'memory'
  | 'subscription'
  | 'installment'
  | 'budget'
  | 'usage'
  | 'automation'
export const notificationKeys = ['notifications'] as const

type NotificationCountSnapshot = {
  unread_count: number
  snoozeDeadline: number | null
}

function countSnapshot(page: NotificationPage): NotificationCountSnapshot {
  return {
    unread_count: page.unread_count,
    snoozeDeadline:
      page.next_snooze_seconds == null ? null : Date.now() + page.next_snooze_seconds * 1000,
  }
}

function inboxFilters(userId: string | undefined): QueryFilters {
  return {
    queryKey: [...notificationKeys, userId],
    // Immutable revision details and next-cycle lookups are not inbox state.
    predicate: ({ queryKey }) => queryKey[2] === 'count' || queryKey[2] === 'list',
  }
}

// Cancel even an initial in-flight snapshot: an older response must not swallow
// an invalidation received while that first request is still running.
export async function invalidateNotifications(
  client: QueryClient,
  userId: string,
  options?: InvalidateOptions
) {
  const filters = inboxFilters(userId)
  await client.cancelQueries(filters)
  await client.invalidateQueries(filters, options)
}

async function patchNotifications(
  endpoint: '/notifications/read' | '/notifications/state',
  update: NotificationReadUpdate | NotificationStateUpdate
) {
  let result: NotificationReadResult | undefined
  for (let start = 0; start < update.ids.length; start += 500) {
    result = await customFetch<NotificationReadResult>(endpoint, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...update, ids: update.ids.slice(start, start + 500) }),
    })
  }
  return result
}

async function applyAcknowledgement(
  client: QueryClient,
  userId: string | undefined,
  result: NotificationReadResult | undefined
) {
  // A pre-write snapshot must not overwrite the acknowledged count/read state.
  await client.cancelQueries(inboxFilters(userId))
  if (result) {
    client.setQueryData<NotificationCountSnapshot>(
      [...notificationKeys, userId, 'count'],
      (previous) => ({ snoozeDeadline: null, ...previous, unread_count: result.unread_count })
    )
  }
}

export function useNotificationCount() {
  const { me } = useUserAuth()
  const client = useQueryClient()
  const query = useQuery({
    queryKey: [...notificationKeys, me?.id, 'count'],
    queryFn: async ({ signal }) => {
      const page = await customFetch<NotificationPage>('/notifications?limit=1', {}, signal)
      return countSnapshot(page)
    },
    enabled: Boolean(me?.authenticated && me.id),
    staleTime: Number.POSITIVE_INFINITY,
  })
  // Snooze is a time transition, not a database mutation. Schedule only the
  // next actual deadline, relative to the server clock; idle inboxes do no work.
  useEffect(() => {
    const deadline = query.data?.snoozeDeadline
    if (!me?.authenticated || !me.id || deadline == null) return
    const timer = setTimeout(
      () => {
        void invalidateNotifications(client, me.id)
      },
      Math.min(2_147_483_647, Math.max(0, deadline - Date.now()) + 50)
    )
    return () => clearTimeout(timer)
  }, [client, me?.authenticated, me?.id, query.data?.snoozeDeadline])
  return { ...query, data: query.data?.unread_count }
}

export function useNotifications(
  categories: NotificationCategory[],
  unread: boolean,
  favorite = false,
  showSnoozed = false
) {
  const { me } = useUserAuth()
  return useInfiniteQuery<
    NotificationPage,
    Error,
    InfiniteData<NotificationPage>,
    readonly unknown[],
    number | undefined
  >({
    queryKey: [...notificationKeys, me?.id, 'list', categories, unread, favorite, showSnoozed],
    initialPageParam: undefined as number | undefined,
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[1] === me?.id ? previous : undefined,
    staleTime: Number.POSITIVE_INFINITY,
    queryFn: ({ pageParam, signal }) => {
      const params = new URLSearchParams({
        unread: String(unread),
        favorite: String(favorite),
        show_snoozed: String(showSnoozed),
      })
      for (const category of categories) params.append('category', category)
      if (pageParam !== undefined) params.set('before', String(pageParam))
      return customFetch<NotificationPage>(`/notifications?${params}`, {}, signal)
    },
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    enabled: Boolean(me?.authenticated && me.id),
  })
}

export function useNotificationRead() {
  const client = useQueryClient()
  const { me } = useUserAuth()
  return useMutation({
    scope: { id: `notifications:${me?.id}` },
    mutationFn: (update: NotificationReadUpdate) =>
      patchNotifications('/notifications/read', update),
    onSuccess: async (result, update) => {
      await applyAcknowledgement(client, me?.id, result)
      const ids = new Set(update.ids)
      client.setQueriesData<InfiniteData<NotificationPage>>(
        { queryKey: [...notificationKeys, me?.id, 'list'] },
        (previous) =>
          previous && {
            ...previous,
            pages: previous.pages.map((page) => ({
              ...page,
              unread_count: result?.unread_count ?? page.unread_count,
              items: page.items.map((item) =>
                ids.has(item.id)
                  ? {
                      ...item,
                      read_at:
                        update.read === false ? null : (item.read_at ?? new Date().toISOString()),
                    }
                  : item
              ),
            })),
          }
      )
    },
    onSettled: () => {
      // Keep loaded rows mounted; background reads reconcile filtered membership.
      // Also reconcile partial success if a later 500-item batch failed.
      return client.invalidateQueries(inboxFilters(me?.id))
    },
  })
}

export function useNotificationState() {
  const client = useQueryClient()
  const { me } = useUserAuth()
  return useMutation({
    scope: { id: `notifications:${me?.id}` },
    mutationFn: (update: NotificationStateUpdate) =>
      patchNotifications('/notifications/state', update),
    onSuccess: (result) => applyAcknowledgement(client, me?.id, result),
    onSettled: () => client.invalidateQueries(inboxFilters(me?.id)),
  })
}
