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
