/**
 * Shared API Layer
 *
 * API client, types, React Query hooks, and Zod schemas.
 *
 * Architecture (v2.0 - Orval):
 * - Types: Auto-generated from OpenAPI via Orval
 * - Hooks: Auto-generated React Query hooks via Orval
 * - Fetcher: Custom fetch wrapper with auth (fetcher.ts)
 * - Runtime events: Hand-written Zod schemas used by the WebSocket client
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
export * from './generated/endpoints/transactions/transactions'
export * from './generated/endpoints/market-data/market-data'
export * from './generated/endpoints/accounts/accounts'
export * from './generated/endpoints/ledgers/ledgers'
export * from './generated/endpoints/categories/categories'
export * from './generated/endpoints/installments/installments'
// Agent endpoints are intentionally not barrel-exported; chat uses the
// resident WebSocket transport in `ws.ts`.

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
export { useHealthCheck } from './hooks'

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
  ChatAnalysisRequest,
  TacticalActionProtocol,
  StrategicSimulationMatrix,
  DeepContextFramework,
  GeneralAdviceResponse,
  MonetaryAmount,
  ComplianceAudit,
  SummaryCard,
  ExecutionStep,
  Scenario,
  EligibilityItem,
  // Legacy types
  PositionItem,
  Projection,
  Assessment,
} from './types'

// ============================================================================
// Runtime event schemas (Hand-written with Zod validation)
// ============================================================================

export {
  // Zod Schemas
  UsageSummarySchema,
  ApprovalRowSchema,
  LogChunkSchema,
  normalizeToolDisplay,
  ToolDisplayPayloadSchema,
  ToolExecutionGroupSchema,
  parseRuntimeStreamEvent,
  safeParseRuntimeStreamEvent,
} from './streaming'

export type {
  UsageSummary,
  ApprovalRow,
  LogChunk as StreamLogChunk,
  // Runtime event types
  AssistantMessageDeltaEvent,
  AssistantMessageEvent,
  AssistantMessageStartedEvent,
  AnswerDocumentEvent,
  ArtifactEvent,
  ArtifactPayload,
  ProvenanceLocator,
  ProvenanceRecord,
  RetrievalEvent,
  RetrievalItem,
  RunCompletedEvent,
  RunInterruptedEvent,
  RunError,
  RunFailedEvent,
  RunOutput,
  RunStartedEvent,
  RuntimeStreamEvent,
  TokenUsage,
  NormalizedToolDisplay,
  ToolCapabilityKind,
  ToolDisplayPayload,
  ToolExecutionGroup,
  ToolInteractionKind,
  ToolCallEvent,
  ToolPermissionRequestEvent,
  ToolPermissionResolvedEvent,
  ToolResultEvent,
  ToolSurface,
  VerificationEvent,
  WorkUpdateEvent,
  WorkActivityEvent,
} from './streaming'

export {
  AnswerBlockSchema,
  AnswerDocumentSchema,
  AttributedAnswerSchema,
  AttributionGraphSnapshotSchema,
  ProtocolViolation,
  collectDocumentReferences,
  parseAttributedAnswer,
} from './attribution'

export type {
  AnswerBlock,
  AnswerDocument,
  AttributedAnswer,
  AttributionGraphSnapshot,
  AtomicClaim,
  CanonicalQuantity,
  ClaimAssessment,
  ClaimEvidenceEdge,
  EvidenceItem,
  EvidenceSpan,
  InlineNode,
  SourceRecord as AttributionSourceRecord,
} from './attribution'

// ============================================================================
// Orval Zod Schemas (for REST endpoints)
// ============================================================================

// NOTE: Zod schemas use same names as endpoint responses (e.g., healthHealthGetResponse)
// Import directly from the zod module to avoid conflicts:
//   import { healthHealthGetResponse } from '@/shared/api/generated/zod'
// Exporting as namespace to avoid barrel export conflicts:
export * as zodSchemas from './generated/zod'
