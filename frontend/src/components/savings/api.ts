import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { customFetch } from '@/shared/api/fetcher'
import type {
  PiggyBank,
  PiggyBankListResponse,
  PiggyBankCreateRequest,
  PiggyBankCreateResponse,
  PiggyBankUpdateRequest,
  PiggyBankMoneyRequest,
  PiggyBankEventsResponse,
} from './types'

export const piggyBankKeys = {
  all: ['piggy-banks'] as const,
  list: () => [...piggyBankKeys.all, 'list'] as const,
  detail: (id: string) => [...piggyBankKeys.all, 'detail', id] as const,
  events: (id: string) => [...piggyBankKeys.all, 'events', id] as const,
}

export function usePiggyBanks() {
  return useQuery({
    queryKey: piggyBankKeys.list(),
    queryFn: async () => {
      return customFetch<PiggyBankListResponse>('/piggy-banks/list', { method: 'GET' })
    },
  })
}

export function usePiggyBank(id: string | null) {
  return useQuery({
    queryKey: piggyBankKeys.detail(id ?? ''),
    queryFn: async () => {
      return customFetch<PiggyBank>(`/piggy-banks/${id}`, { method: 'GET' })
    },
    enabled: !!id,
  })
}

export function usePiggyBankEvents(id: string | null) {
  return useQuery({
    queryKey: piggyBankKeys.events(id ?? ''),
    queryFn: async () => {
      return customFetch<PiggyBankEventsResponse>(`/piggy-banks/${id}/events`, { method: 'GET' })
    },
    enabled: !!id,
  })
}

export function useCreatePiggyBank() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (request: PiggyBankCreateRequest) => {
      return customFetch<PiggyBankCreateResponse>('/piggy-banks', {
        method: 'POST',
        body: request,
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: piggyBankKeys.all })
    },
  })
}

export function useUpdatePiggyBank() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ id, ...request }: PiggyBankUpdateRequest & { id: string }) => {
      return customFetch<PiggyBankCreateResponse>(`/piggy-banks/${id}`, {
        method: 'PUT',
        body: request,
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: piggyBankKeys.all })
    },
  })
}

export function useDeletePiggyBank() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (id: string) => {
      return customFetch<{ success: boolean; message: string }>(`/piggy-banks/${id}`, {
        method: 'DELETE',
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: piggyBankKeys.all })
    },
  })
}

export function useAddMoney() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ id, amount }: { id: string; amount: number }) => {
      return customFetch<PiggyBankCreateResponse>(`/piggy-banks/${id}/add`, {
        method: 'POST',
        body: { amount },
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: piggyBankKeys.all })
    },
  })
}

export function useRemoveMoney() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ id, amount }: { id: string; amount: number }) => {
      return customFetch<PiggyBankCreateResponse>(`/piggy-banks/${id}/remove`, {
        method: 'POST',
        body: { amount },
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: piggyBankKeys.all })
    },
  })
}
