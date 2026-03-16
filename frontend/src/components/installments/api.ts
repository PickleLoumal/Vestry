import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { customFetch } from '@/shared/api/fetcher'
import type {
  InstallmentAutoPostResponse,
  InstallmentListResponse,
  InstallmentSettlePreviewRequest,
  InstallmentSettlePreviewResponse,
  InstallmentSettleRequest,
  InstallmentSettleResponse,
} from '@/shared/api/generated/model'

export const installmentKeys = {
  all: ['installments'] as const,
  list: (activeOnly?: boolean) => [...installmentKeys.all, 'list', activeOnly] as const,
}

export function useInstallments(activeOnly = false) {
  const params = new URLSearchParams()
  if (activeOnly) {
    params.set('active_only', 'true')
  }

  const url = params.toString() ? `/installments?${params.toString()}` : '/installments'

  return useQuery({
    queryKey: installmentKeys.list(activeOnly),
    queryFn: () =>
      customFetch<InstallmentListResponse>(url, {
        method: 'GET',
      }),
    staleTime: 60_000,
  })
}

export function usePreviewInstallmentSettle() {
  return useMutation({
    mutationFn: (request: InstallmentSettlePreviewRequest) =>
      customFetch<InstallmentSettlePreviewResponse>('/installments/settle/preview', {
        method: 'POST',
        body: request,
      }),
  })
}

export function useSettleInstallment() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (request: InstallmentSettleRequest) =>
      customFetch<InstallmentSettleResponse>('/installments/settle', {
        method: 'POST',
        body: request,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: installmentKeys.all })
      queryClient.invalidateQueries({ queryKey: ['transactions'] })
      queryClient.invalidateQueries({ queryKey: ['quant'] })
    },
  })
}

export function useRunInstallmentAutoPost() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: () =>
      customFetch<InstallmentAutoPostResponse>('/installments/auto-post', {
        method: 'POST',
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: installmentKeys.all })
      queryClient.invalidateQueries({ queryKey: ['transactions'] })
      queryClient.invalidateQueries({ queryKey: ['quant'] })
    },
  })
}
