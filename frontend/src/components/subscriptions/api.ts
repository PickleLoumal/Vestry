import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { customFetch } from '@/shared/api/fetcher'
import type {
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
