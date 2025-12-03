/**
 * API React Query Hooks
 *
 * TanStack Query hooks for API operations.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient, type ChatAnalyzeParams } from './client'

// Query keys
export const queryKeys = {
  health: ['health'] as const,
  transactionsRaw: (page: number, limit: number) => ['transactions', 'raw', page, limit] as const,
  beancountEntries: (limit: number, maxPages: number) =>
    ['beancount', 'entries', limit, maxPages] as const,
  deepScan: ['agents', 'deepScan'] as const,
}

/**
 * Health check query
 */
export function useHealthCheck() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: () => apiClient.health(),
    refetchInterval: 30000, // 30 seconds
  })
}

/**
 * Deep scan mutation
 */
export function useDeepScan() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (params?: { portfolio?: string[]; query?: string }) =>
      apiClient.deepScan(params?.portfolio, params?.query),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.deepScan })
    },
  })
}

/**
 * Chat analysis mutation
 */
export function useChatAnalysis() {
  return useMutation({
    mutationFn: (params: ChatAnalyzeParams) => apiClient.chatAnalyze(params),
  })
}

/**
 * Beancount query mutation
 */
export function useBeancountQuery() {
  return useMutation({
    mutationFn: (params: {
      query: string
      limit?: number
      maxPages?: number
      useCache?: boolean
    }) => apiClient.queryBeancount(params.query, params.limit, params.maxPages, params.useCache),
  })
}

/**
 * Raw transactions query
 */
export function useTransactionsRaw(page = 1, limit = 50) {
  return useQuery({
    queryKey: queryKeys.transactionsRaw(page, limit),
    queryFn: () => apiClient.getTransactionsRaw(page, limit),
  })
}

