import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { customFetch } from '@/shared/api/fetcher'
import type {
  InstallmentAutoPostResponse,
  InstallmentListResponse,
  InstallmentResponse,
  InstallmentSettlePreviewResponse,
  InstallmentSettleRequest,
  InstallmentSettleResponse,
  InstallmentUpdateRequest,
} from '@/shared/api/generated/model'

export type InstallmentConversionContextInput = {
  statement_amount?: number
  statement_period_start?: string
  statement_period_end?: string
  statement_note?: string
}

export type InstallmentSettleRequestInput = InstallmentSettleRequest & {
  conversion_context?: InstallmentConversionContextInput
  exclude_from_budget?: boolean
  exclude_from_ei?: boolean
}

export type InstallmentSettlePreviewData = Omit<InstallmentSettlePreviewResponse, 'summary'> & {
  summary: InstallmentSettlePreviewResponse['summary'] & {
    fee_total?: number
    fee_per_period?: number
    conversion_context?: InstallmentConversionContextInput | null
    exclude_from_budget?: boolean
    exclude_from_ei?: boolean
  }
}

export type InstallmentSettleResult = InstallmentSettleResponse & {
  adjustment_transaction_id?: string | null
}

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
    mutationFn: (request: InstallmentSettleRequestInput) =>
      customFetch<InstallmentSettlePreviewData>('/installments/settle/preview', {
        method: 'POST',
        body: request,
      }),
  })
}

export function useSettleInstallment() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (request: InstallmentSettleRequestInput) =>
      customFetch<InstallmentSettleResult>('/installments/settle', {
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
