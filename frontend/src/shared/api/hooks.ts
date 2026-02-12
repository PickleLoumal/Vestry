/**
 * API React Query Hooks
 *
 * TanStack Query hooks for API operations.
 */

import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'

// Query keys
export const queryKeys = {
  health: ['health'] as const,
  transactionsRaw: (page: number, limit: number) => ['transactions', 'raw', page, limit] as const,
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
 * Raw transactions query
 */
export function useTransactionsRaw(page = 1, limit = 50) {
  return useQuery({
    queryKey: queryKeys.transactionsRaw(page, limit),
    queryFn: () => apiClient.getTransactionsRaw(page, limit),
  })
}
