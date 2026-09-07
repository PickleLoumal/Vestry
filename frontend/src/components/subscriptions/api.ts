import { ApiError, customFetch } from '@/shared/api/fetcher'
import type {
  SubscriptionAppStoreLookupResponse,
  SubscriptionCreateRequest,
  SubscriptionListResponse,
  SubscriptionOccurrenceResponse,
  SubscriptionPauseRequest,
  SubscriptionResponse,
  SubscriptionUpdateRequest,
} from '@/shared/api/generated/model'
import { listSubscriptionOccurrencesSubscriptionsOccurrencesGetResponse } from '@/shared/api/generated/zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

export const subscriptionKeys = {
  all: ['subscriptions'] as const,
  list: (activeOnly: boolean, asOf: string) =>
    [...subscriptionKeys.all, 'list', activeOnly, asOf] as const,
  occurrences: (start: string, end: string, asOf: string) =>
    [...subscriptionKeys.all, 'occurrences', start, end, asOf] as const,
  appStoreLookup: (sourceUrl?: string | null) =>
    [...subscriptionKeys.all, 'app-store-lookup', sourceUrl] as const,
}

export function getSubscriptionsListUrl(activeOnly: boolean, asOf: string): string {
  const params = new URLSearchParams()
  params.set('active_only', activeOnly ? 'true' : 'false')
  params.set('as_of', asOf)
  return `/subscriptions?${params.toString()}`
}

export function useSubscriptions(activeOnly: boolean, asOf: string) {
  const url = getSubscriptionsListUrl(activeOnly, asOf)

  return useQuery({
    queryKey: subscriptionKeys.list(activeOnly, asOf),
    queryFn: () =>
      customFetch<SubscriptionListResponse>(url, {
        method: 'GET',
      }),
    staleTime: 60_000,
  })
}

export function getSubscriptionOccurrencesUrl(start: string, end: string, asOf: string): string {
  const params = new URLSearchParams()
  params.set('start_date', start)
  params.set('end_date', end)
  params.set('as_of', asOf)
  params.set('active_only', 'false')
  return `/subscriptions/occurrences?${params.toString()}`
}

export const subscriptionOccurrenceItemsSchema =
  listSubscriptionOccurrencesSubscriptionsOccurrencesGetResponse.transform(
    (response) => response.items
  )

export function useSubscriptionOccurrences(start: string, end: string, asOf: string) {
  return useQuery({
    queryKey: subscriptionKeys.occurrences(start, end, asOf),
    queryFn: () =>
      customFetch<SubscriptionOccurrenceResponse[]>(
        getSubscriptionOccurrencesUrl(start, end, asOf),
        {
          method: 'GET',
          zodSchema: subscriptionOccurrenceItemsSchema,
        }
      ),
    staleTime: 60_000,
  })
}

export function getSubscriptionAppStoreLookupUrl(sourceUrl: string): string {
  const params = new URLSearchParams()
  params.set('url', sourceUrl)
  params.set('country', 'us')
  return `/subscriptions/app-store/lookup?${params.toString()}`
}

export function lookupSubscriptionAppStore(sourceUrl: string) {
  return customFetch<SubscriptionAppStoreLookupResponse>(
    getSubscriptionAppStoreLookupUrl(sourceUrl)
  )
}

const appStoreArtworkCache = new Map<string, string | null>()
const appStoreArtworkRequests = new Map<string, Promise<string | null>>()

function getAppStoreArtworkStorageKey(sourceUrl: string): string {
  return `vestry:subscription-app-store-artwork:${sourceUrl}`
}

export function getCachedSubscriptionAppStoreArtwork(sourceUrl?: string | null): string | null {
  const trimmed = sourceUrl?.trim()
  if (!trimmed) return null

  if (appStoreArtworkCache.has(trimmed)) {
    return appStoreArtworkCache.get(trimmed) ?? null
  }

  if (typeof window === 'undefined') return null

  const cached = window.localStorage.getItem(getAppStoreArtworkStorageKey(trimmed))
  if (cached) {
    appStoreArtworkCache.set(trimmed, cached)
    return cached
  }

  return null
}

export function lookupSubscriptionAppStoreArtworkCached(sourceUrl: string): Promise<string | null> {
  const trimmed = sourceUrl.trim()
  if (!trimmed) return Promise.resolve(null)

  const cached = getCachedSubscriptionAppStoreArtwork(trimmed)
  if (cached) return Promise.resolve(cached)

  const existing = appStoreArtworkRequests.get(trimmed)
  if (existing) return existing

  const request = lookupSubscriptionAppStore(trimmed)
    .then((metadata) => {
      const artworkUrl = metadata.artwork_url ?? null
      appStoreArtworkCache.set(trimmed, artworkUrl)
      if (artworkUrl && typeof window !== 'undefined') {
        window.localStorage.setItem(getAppStoreArtworkStorageKey(trimmed), artworkUrl)
      }
      return artworkUrl
    })
    .catch(() => {
      appStoreArtworkCache.set(trimmed, null)
      return null
    })
    .finally(() => {
      appStoreArtworkRequests.delete(trimmed)
    })

  appStoreArtworkRequests.set(trimmed, request)
  return request
}

export function useSubscriptionAppStoreLookup(sourceUrl?: string | null) {
  const trimmed = sourceUrl?.trim()

  return useQuery({
    queryKey: subscriptionKeys.appStoreLookup(trimmed),
    queryFn: () => lookupSubscriptionAppStore(trimmed || ''),
    enabled: Boolean(trimmed),
    staleTime: 24 * 60 * 60 * 1000,
    retry: false,
  })
}

export function useCreateSubscription() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (request: SubscriptionCreateRequest) =>
      customFetch<SubscriptionResponse>('/subscriptions', {
        method: 'POST',
        body: request,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: subscriptionKeys.all })
    },
  })
}

export function useUpdateSubscription() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ id, ...request }: SubscriptionUpdateRequest & { id: string }) =>
      customFetch<SubscriptionResponse>(`/subscriptions/${id}`, {
        method: 'PATCH',
        body: request,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: subscriptionKeys.all })
    },
  })
}

export function useDeleteSubscription() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ id, expectedVersion }: { id: string; expectedVersion: number }) =>
      customFetch<{ success: boolean; message: string }>(
        `/subscriptions/${id}?expected_version=${expectedVersion}`,
        {
          method: 'DELETE',
        }
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: subscriptionKeys.all })
    },
  })
}

export function useSubscriptionLifecycle() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({
      id,
      action,
      ...request
    }: SubscriptionPauseRequest & {
      id: string
      action: 'pause' | 'resume'
    }) =>
      customFetch<SubscriptionResponse>(`/subscriptions/${id}/${action}`, {
        method: 'POST',
        body: request,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: subscriptionKeys.all }),
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        return queryClient.invalidateQueries({ queryKey: subscriptionKeys.all })
      }
    },
  })
}
