/**
 * Shared API Layer
 *
 * API client, types, React Query hooks, and Zod schemas.
 *
 * Architecture (v2.0 - Orval):
 * - Types: Auto-generated from OpenAPI via Orval
 * - Hooks: Auto-generated React Query hooks via Orval
 * - Fetcher: Custom fetch wrapper with auth (fetcher.ts)
 * - Streaming: Hand-written SSE/NDJSON parsers (streaming.ts)
 *
 * Usage:
 *   // Orval-generated hooks (preferred)
 *   import { useQuantDeepscanQuantDeepscanPost } from '@/shared/api/generated/endpoints/quant/quant'
 *
 *   // Or via barrel export
 *   import { useQuantDeepscanQuantDeepscanPost } from '@/shared/api'
 *
 *   // Types
 *   import type { QuantReport, LogChunk } from '@/shared/api'
 */

// ============================================================================
// Orval Generated (v2.0 - Primary)
// ============================================================================

// Endpoints (React Query hooks)
export * from './generated/endpoints/health/health'
export * from './generated/endpoints/quant/quant'
export * from './generated/endpoints/agents/agents'
export * from './generated/endpoints/transactions/transactions'
export * from './generated/endpoints/market-data/market-data'
export * from './generated/endpoints/accounts/accounts'
export * from './generated/endpoints/ledgers/ledgers'
export * from './generated/endpoints/categories/categories'
export * from './generated/endpoints/installments/installments'

// Types (auto-generated from Pydantic models)
export type * from './generated/model'

// ============================================================================
// Custom Fetcher
// ============================================================================

export { customFetch, ApiError, ValidationError } from './fetcher'

// ============================================================================
// Legacy (deprecated - use Orval hooks instead)
// ============================================================================

/** @deprecated Use Orval-generated hooks instead */
export { apiClient } from './client'

/** @deprecated Use Orval-generated hooks instead */
export { useHealthCheck, useTransactionsRaw } from './hooks'

// ============================================================================
// Frontend-only Types (not from OpenAPI)
// ============================================================================

// These are UI-specific types not generated from backend
export type {
  // Log/Console types
  LogType,
  LogEntry,
  ExecutionLogEntry,
  // Scout types
  ScoutSignal,
  ScoutData,
  ScoutIntel,
  // Quant types
  QuantSimulation,
  NetWorthData,
  SurvivalRunwayData,
  BurnRateData,
  QuantMetricsSummary,
  QuantData,
  // Chat types
  ChatResult,
  ChatResponse,
  // Legacy types
  PositionItem,
  Projection,
  Assessment,
} from './types'

// ============================================================================
// Streaming (Hand-written with Zod validation)
// ============================================================================

export {
  // Zod Schemas
  FactRowSchema,
  AnalysisTextPartSchema,
  AnalysisRefPartSchema,
  AnalysisPartSchema,
  FormulaFactIdsSchema,
  SourceRowSchema,
  UsageSummarySchema,
  ApprovalRowSchema,
  LogChunkSchema,
  ProgressChunkSchema,
  ErrorChunkSchema,
  ResultChunkSchema,
  TextStreamChunkSchema,
  StreamChunkSchema,
  DataReferenceSchema,
  // Verification Schemas (Guardian Phase 2)
  VerifiedClaimSchema,
  VerificationMapSchema,
  // Parser
  parseSseResponse,
  parseStreamingResponse,
  createStreamRequest,
  streamAgentChat,
} from './streaming'

export type {
  FactRow,
  AnalysisTextPart,
  AnalysisRefPart,
  AnalysisPart,
  FormulaFactIds,
  SourceRow,
  UsageSummary,
  ApprovalRow,
  // Streaming types (inferred from Zod)
  LogChunk as StreamLogChunk, // Aliased to avoid conflict with generated LogChunk
  ProgressChunk as StreamProgressChunk,
  ErrorChunk as StreamErrorChunk,
  ResultChunk as StreamResultChunk,
  TextStreamChunk as StreamTextStreamChunk,
  StreamChunk,
  StreamParserOptions,
  UseAgentStreamOptions,
  DataReference,
  AnalysisSseEvent,
  SseDonePayload,
  SseErrorChunk,
  SseErrorPayload,
  SseFactPayload,
  SseRefPayload,
  SseApprovalPayload,
  SseSourcePayload,
  SseTextPayload,
  SseThinkingPayload,
  SseToolEndPayload,
  SseToolStartPayload,
  SseParserOptions,
  // Verification types (Guardian Phase 2)
  VerifiedClaim,
  VerificationMap,
} from './streaming'

// ============================================================================
// Orval Zod Schemas (for REST endpoints)
// ============================================================================

// NOTE: Zod schemas use same names as endpoint responses (e.g., healthHealthGetResponse)
// Import directly from the zod module to avoid conflicts:
//   import { healthHealthGetResponse } from '@/shared/api/generated/zod'
// Exporting as namespace to avoid barrel export conflicts:
export * as zodSchemas from './generated/zod'

