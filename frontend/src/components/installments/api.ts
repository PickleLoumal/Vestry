import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { customFetch } from '@/shared/api/fetcher'
import type {
  InstallmentAutoPostResponse,
  InstallmentCreateRequest,
  InstallmentListResponse,
  InstallmentPreviewRequest,
  InstallmentPreviewResponse,
  InstallmentResponse,
  InstallmentUpdateRequest,
} from '@/shared/api/generated/model'

export type InstallmentPreviewInput = InstallmentPreviewRequest
export type InstallmentPreviewData = InstallmentPreviewResponse

export const installmentKeys = {
  all: ['installments'] as const,
  list: (activeOnly?: boolean) => [...installmentKeys.all, 'list', activeOnly] as const,
}

export function useInstallments(activeOnly = false) {
  const params = new URLSearchParams()
  if (activeOnly) params.set('active_only', 'true')
  const url = params.toString() ? `/installments?${params.toString()}` : '/installments'

  return useQuery({
    queryKey: installmentKeys.list(activeOnly),
    queryFn: () => customFetch<InstallmentListResponse>(url, { method: 'GET' }),
    staleTime: 60_000,
  })
}

export function usePreviewInstallment() {
  return useMutation({
    mutationFn: (request: InstallmentPreviewInput) =>
      customFetch<InstallmentPreviewData>('/installments/preview', {
        method: 'POST',
        body: request,
      }),
  })
}

export function useCreateInstallment() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (request: InstallmentCreateRequest) =>
      customFetch<InstallmentResponse>('/installments', {
        method: 'POST',
        body: request,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: installmentKeys.all })
      void invalidateLedgerDerivedQueries(queryClient)
    },
  })
}

export function useUpdateInstallment() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({
      installmentId,
      data,
    }: {
      installmentId: string
      data: InstallmentUpdateRequest
    }) =>
      customFetch<InstallmentResponse>(`/installments/${installmentId}`, {
        method: 'PATCH',
        body: data,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: installmentKeys.all })
      void invalidateLedgerDerivedQueries(queryClient)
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
      void invalidateLedgerDerivedQueries(queryClient)
    },
  })
}
