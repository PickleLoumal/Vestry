import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { customFetch } from '@/shared/api/fetcher'
import type {
  InstallmentCreateRequest,
  InstallmentDeletePreviewResponse,
  InstallmentDeleteRequest,
  InstallmentDeleteResponse,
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
    onSuccess: (updated) => {
      queryClient.setQueriesData<InstallmentListResponse>(
        { queryKey: [...installmentKeys.all, 'list'] },
        (current) =>
          current
            ? {
                ...current,
                items: current.items.map((plan) => (plan.id === updated.id ? updated : plan)),
              }
            : current
      )
      queryClient.invalidateQueries({ queryKey: installmentKeys.all })
      void invalidateLedgerDerivedQueries(queryClient)
    },
  })
}

export function previewInstallmentUpdate(installmentId: string, data: InstallmentUpdateRequest) {
  return customFetch<InstallmentResponse>(`/installments/${installmentId}/preview`, {
    method: 'POST',
    body: data,
  })
}

export function previewInstallmentDelete(installmentId: string) {
  return customFetch<InstallmentDeletePreviewResponse>(
    `/installments/${installmentId}/delete-preview`,
    { method: 'GET' }
  )
}

export function useDeleteInstallment() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      installmentId,
      data,
    }: { installmentId: string; data: InstallmentDeleteRequest }) =>
      customFetch<InstallmentDeleteResponse>(`/installments/${installmentId}`, {
        method: 'DELETE',
        body: data,
      }),
    onSuccess: (_result, { installmentId }) => {
      queryClient.setQueriesData<InstallmentListResponse>(
        { queryKey: [...installmentKeys.all, 'list'] },
        (current) =>
          current
            ? {
                ...current,
                items: current.items.filter((plan) => plan.id !== installmentId),
                total: current.items.some((plan) => plan.id === installmentId)
                  ? current.total - 1
                  : current.total,
              }
            : current
      )
      void queryClient.invalidateQueries({ queryKey: installmentKeys.all })
      void invalidateLedgerDerivedQueries(queryClient)
    },
  })
}
