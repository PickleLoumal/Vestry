import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { customFetch } from './fetcher'

export type PaymentOccurrenceSourceType = 'installment' | 'subscription'
export type PaymentOccurrenceStatus = 'due' | 'posted' | 'overdue'

export interface PaymentOccurrenceItem {
  source_type: PaymentOccurrenceSourceType
  source_id: string
  occurrence_date: string
  status: PaymentOccurrenceStatus
  name: string
  amount: number
  currency: string
  account_id: string
  category_id: string | null
  tags: string[]
  payment_number: number | null
  installments_total: number | null
  transaction_id: string | null
}

export interface PaymentOccurrencesResponse {
  items: PaymentOccurrenceItem[]
  count: number
  start_date: string
  end_date: string
  as_of: string
}

export const paymentOccurrenceKeys = {
  all: ['payment-occurrences'] as const,
  range: (params: { startDate: string; endDate: string; asOf?: string }) =>
    [...paymentOccurrenceKeys.all, params.startDate, params.endDate, params.asOf ?? null] as const,
}

export function getPaymentOccurrences(
  params: { startDate: string; endDate: string; asOf?: string },
  options?: RequestInit
) {
  const searchParams = new URLSearchParams({
    start_date: params.startDate,
    end_date: params.endDate,
  })
  if (params.asOf) {
    searchParams.set('as_of', params.asOf)
  }

  return customFetch<PaymentOccurrencesResponse>(
    `/ledgers/payment-occurrences?${searchParams.toString()}`,
    {
      ...options,
      method: 'GET',
    }
  )
}

export function usePaymentOccurrences(
  params: { startDate: string; endDate: string; asOf?: string; enabled?: boolean },
  options?: { staleTime?: number }
) {
  const { startDate, endDate, asOf, enabled = true } = params

  return useQuery({
    queryKey: paymentOccurrenceKeys.range({ startDate, endDate, asOf }),
    enabled,
    queryFn: ({ signal }) => getPaymentOccurrences({ startDate, endDate, asOf }, { signal }),
    placeholderData: keepPreviousData,
    staleTime: options?.staleTime ?? 30_000,
  })
}
