import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { customFetch } from '@/shared/api/fetcher'
import type {
  SubscriptionAppStoreLookupResponse,
  SubscriptionAutoPostResponse,
  SubscriptionAutoPostRunRequest,
  SubscriptionCreateRequest,
  SubscriptionListResponse,
  SubscriptionResponse,
  SubscriptionUpdateRequest,
} from '@/shared/api/generated/model'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

export const subscriptionKeys = {
  all: ['subscriptions'] as const,
  list: (activeOnly?: boolean) => [...subscriptionKeys.all, 'list', activeOnly] as const,
  appStoreLookup: (sourceUrl?: string | null) =>
    [...subscriptionKeys.all, 'app-store-lookup', sourceUrl] as const,
}

export function getSubscriptionsListUrl(activeOnly = false): string {
  const params = new URLSearchParams()
  params.set('active_only', activeOnly ? 'true' : 'false')
  return `/subscriptions?${params.toString()}`
}

export function useSubscriptions(activeOnly = false) {
  const url = getSubscriptionsListUrl(activeOnly)

  return useQuery({
    queryKey: subscriptionKeys.list(activeOnly),
    queryFn: () =>
      customFetch<SubscriptionListResponse>(url, {
        method: 'GET',
      }),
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
    mutationFn: ({ id }: { id: string }) =>
      customFetch<{ success: boolean; message: string }>(`/subscriptions/${id}`, {
        method: 'DELETE',
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: subscriptionKeys.all })
    },
  })
}

export function useRunAutoPost() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (request: SubscriptionAutoPostRunRequest) =>
      customFetch<SubscriptionAutoPostResponse>('/subscriptions/auto-post/run', {
        method: 'POST',
        body: request,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: subscriptionKeys.all })
      void invalidateLedgerDerivedQueries(queryClient)
    },
  })
}
