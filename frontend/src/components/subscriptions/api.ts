import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { customFetch } from '@/shared/api/fetcher'
import type { SubscriptionResponse, SubscriptionListResponse, SubscriptionCreateRequest, SubscriptionUpdateRequest, SubscriptionAutoPostResponse, SubscriptionAutoPostRunRequest } from '@/shared/api/generated/model'

export const subscriptionKeys = {
  all: ['subscriptions'] as const,
  list: (ledgerId: string, activeOnly?: boolean) =>
    [...subscriptionKeys.all, 'list', ledgerId, activeOnly] as const,
}

export function useSubscriptions(ledgerId: string, activeOnly = false) {
  const params = new URLSearchParams({ ledger_id: ledgerId })
  if (activeOnly) params.set('active_only', 'true')

  return useQuery({
    queryKey: subscriptionKeys.list(ledgerId, activeOnly),
    queryFn: () =>
      customFetch<SubscriptionListResponse>(`/subscriptions?${params.toString()}`, {
        method: 'GET',
      }),
    enabled: !!ledgerId,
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
    mutationFn: ({
      id,
      ledgerId,
      ...request
    }: SubscriptionUpdateRequest & { id: string; ledgerId: string }) =>
      customFetch<SubscriptionResponse>(
        `/subscriptions/${id}?ledger_id=${encodeURIComponent(ledgerId)}`,
        { method: 'PATCH', body: request }
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: subscriptionKeys.all })
    },
  })
}

export function useDeleteSubscription() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ id, ledgerId }: { id: string; ledgerId: string }) =>
      customFetch<{ success: boolean; message: string }>(
        `/subscriptions/${id}?ledger_id=${encodeURIComponent(ledgerId)}`,
        { method: 'DELETE' }
      ),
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
      queryClient.invalidateQueries({ queryKey: ['transactions'] })
    },
  })
}
