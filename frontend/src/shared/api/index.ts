/**
 * Shared API Layer
 *
 * API client, types, React Query hooks, and Zod schemas.
 */

export { apiClient } from './client'
export { useHealthCheck, useDeepScan, useChatAnalysis, useBeancountQuery, useTransactionsRaw } from './hooks'
export type * from './types'

// Zod schemas for runtime validation
export * from './schemas'

