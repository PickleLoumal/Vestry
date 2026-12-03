/**
 * Shared API Layer
 *
 * API client, types, React Query hooks, and Zod schemas.
 *
 * Architecture (v2.0 - Orval):
 * - Types: Auto-generated from OpenAPI via Orval
 * - Hooks: Auto-generated React Query hooks via Orval
 * - Fetcher: Custom fetch wrapper with auth (fetcher.ts)
 * - Runtime contracts: Shared Zod schemas consumed by the frontend and CLI
 *
 * Usage:
 *   // Orval-generated hooks (preferred)
 *   import { useFinancialReportFinancialReportPost } from '@/shared/api/generated/endpoints/financial/financial'
 *
 *   // Or via barrel export
 *   import { useFinancialReportFinancialReportPost } from '@/shared/api'
 *
 *   // Types
 *   import type { FinancialReport, LogChunk } from '@/shared/api'
 */

// ============================================================================
// Orval Generated (v2.0 - Primary)
// ============================================================================

// Endpoints (React Query hooks)
export * from './generated/endpoints/health/health'
export * from './generated/endpoints/financial/financial'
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

export {
  customFetch,
  customFetchBlob,
  ApiError,
  ArtifactIntegrityError,
  ValidationError,
} from './fetcher'

// ============================================================================
// Shared runtime event schemas (frontend and CLI consume the same package)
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
  StreamErrorEvent,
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
} from '@vestry/runtime-contracts'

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
} from '@vestry/runtime-contracts'

// ============================================================================
// Orval Zod Schemas (for REST endpoints)
// ============================================================================

// NOTE: Zod schemas use same names as endpoint responses (e.g., HealthHealthGetResponse)
// Import directly from the zod module to avoid conflicts:
//   import { HealthHealthGetResponse } from '@/shared/api/generated/zod'
// Exporting as namespace to avoid barrel export conflicts:
export * as zodSchemas from './generated/zod'
