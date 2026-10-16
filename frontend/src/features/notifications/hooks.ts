import { useUserAuth } from '@/contexts/UserAuthContext'
import { customFetch } from '@/shared/api'
import {
  type InfiniteData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import type {
  NotificationPage,
  NotificationReadResult,
  NotificationReadUpdate,
  NotificationStateUpdate,
} from '@/shared/api/generated/model'

export type NotificationCategory =
  | 'memory'
  | 'subscription'
  | 'installment'
  | 'budget'
  | 'usage'
  | 'automation'
export const notificationKeys = ['notifications'] as const

export function useNotificationCount() {
  const { me } = useUserAuth()
  return useQuery({
    queryKey: [...notificationKeys, me?.id, 'count'],
    queryFn: ({ signal }) => customFetch<NotificationPage>('/notifications?limit=1', {}, signal),
    select: (page) => page.unread_count,
    enabled: Boolean(me?.authenticated && me.id),
    staleTime: 15_000,
    refetchInterval: 30_000,
  })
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
    staleTime: 30_000,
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
    refetchInterval: 30_000,
  })
}

export function useNotificationRead() {
  const client = useQueryClient()
  const { me } = useUserAuth()
  return useMutation({
    scope: { id: `notifications:${me?.id}` },
    mutationFn: async (update: NotificationReadUpdate) => {
      let result: NotificationReadResult | undefined
      for (let start = 0; start < update.ids.length; start += 500) {
        result = await customFetch<NotificationReadResult>('/notifications/read', {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...update, ids: update.ids.slice(start, start + 500) }),
        })
      }
      return result
    },
    onSuccess: async (result, update) => {
      // A pre-write poll must not overwrite the acknowledged count/read state.
      await client.cancelQueries({ queryKey: [...notificationKeys, me?.id] })
      client.setQueryData<NotificationPage>(
        [...notificationKeys, me?.id, 'count'],
        (previous) =>
          previous && { ...previous, unread_count: result?.unread_count ?? previous.unread_count }
      )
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
      return client.invalidateQueries({ queryKey: [...notificationKeys, me?.id] })
    },
  })
}

export function useNotificationState() {
  const client = useQueryClient()
  const { me } = useUserAuth()
  return useMutation({
    scope: { id: `notifications:${me?.id}` },
    mutationFn: async (update: NotificationStateUpdate) => {
      let result: NotificationReadResult | undefined
      for (let start = 0; start < update.ids.length; start += 500) {
        result = await customFetch<NotificationReadResult>('/notifications/state', {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...update, ids: update.ids.slice(start, start + 500) }),
        })
      }
      return result
    },
    onSuccess: async (result) => {
      await client.cancelQueries({ queryKey: [...notificationKeys, me?.id] })
      client.setQueryData<NotificationPage>(
        [...notificationKeys, me?.id, 'count'],
        (previous) =>
          previous && { ...previous, unread_count: result?.unread_count ?? previous.unread_count }
      )
    },
    onSettled: () => client.invalidateQueries({ queryKey: [...notificationKeys, me?.id] }),
  })
}
