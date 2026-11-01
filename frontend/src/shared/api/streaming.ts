/**
 * Runtime event schemas shared by the resident WebSocket chat runtime.
 */

import { type TokenUsage, TokenUsageSchema } from '@vestry/runtime-contracts'
import { z } from 'zod'

export const UsageSummarySchema = TokenUsageSchema

export const ApprovalRowSchema = z.object({
  proposal_id: z.string().min(1),
  action_type: z.string().min(1),
  summary: z.string().min(1),
  details: z.record(z.string(), z.unknown()).default({}),
  impact: z.record(z.string(), z.unknown()).nullable().optional(),
})

/** Nested proposal revision as emitted in tool output / API `proposal_group` items. */
export const ProposalRevisionPayloadSchema = z.object({
  revision_id: z.string().min(1),
  supersedes_revision_id: z.string().nullable().optional(),
  summary: z.string().optional().default(''),
  details: z.record(z.string(), z.unknown()).optional().default({}),
  impact_snapshot: z.record(z.string(), z.unknown()).optional().default({}),
  payload: z.record(z.string(), z.unknown()).optional().default({}),
  status: z.string().optional().default('pending'),
  created_at: z.string().optional(),
})

const StrOr = (fallback: string) => (v: unknown) => (v == null || v === '' ? fallback : v)

export const ProposalItemPayloadSchema = z.object({
  item_id: z.string().min(1),
  display_order: z.coerce.number(),
  action_type: z.preprocess(StrOr('create_transaction'), z.string()),
  status: z.preprocess(StrOr('pending'), z.string()),
  execution_result: z.record(z.string(), z.unknown()).nullable().optional(),
  current_revision: ProposalRevisionPayloadSchema,
})

export const ProposalGroupPayloadSchema = z.object({
  group_id: z.string().min(1),
  kind: z.preprocess(StrOr('transaction_batch'), z.string()),
  status: z.preprocess(StrOr('pending'), z.string()),
  title: z.preprocess(StrOr(''), z.string()),
  summary: z.preprocess(StrOr(''), z.string()),
  version: z.coerce.number().default(1),
  created_at: z.string().optional(),
  approved_at: z.string().nullable().optional(),
  executed_at: z.string().nullable().optional(),
  expires_at: z.string().nullable().optional(),
  approval_grant: z
    .object({
      mode: z.enum(['manual', 'approve_for_me', 'unlimited']),
      grant_id: z.string().nullable(),
      updated_at: z.string().nullable(),
    })
    .nullable()
    .optional(),
  automatic_approval_error: z.string().nullable().optional(),
  items: z.array(ProposalItemPayloadSchema).min(1),
})

export type ProposalGroupPayload = z.infer<typeof ProposalGroupPayloadSchema>

/** Validate a `proposal_group` object (API or tool nested field). */
export function parseProposalGroupPayload(value: unknown): ProposalGroupPayload | null {
  const parsed = ProposalGroupPayloadSchema.safeParse(value)
  return parsed.success ? parsed.data : null
}

/**
 * Extract and validate the typed proposal result, independently of its tool name.
 */
export function parseProposalGroupFromToolOutput(output: unknown): ProposalGroupPayload | null {
  if (!output || typeof output !== 'object' || Array.isArray(output)) {
    return null
  }
  const root = output as Record<string, unknown>
  if (root.kind === 'tool_result_reference') {
    return null
  }
  const pg = root.proposal_group
  if (!pg || typeof pg !== 'object' || Array.isArray(pg)) {
    return null
  }
  return parseProposalGroupPayload(pg)
}

export const LogChunkSchema = z.object({
  type: z.literal('log'),
  agent: z.enum(['orchestrator', 'quant', 'guardian', 'strategist']),
  action: z.string().min(1),
  timestamp: z.number().optional(),
  metadata: z.record(z.string(), z.unknown()).optional(),
  elapsed_ms: z.number().optional(),
  phase: z.enum(['init', 'memory', 'tools', 'synthesis', 'complete']).optional(),
})

export type LogChunk = z.infer<typeof LogChunkSchema>
export type UsageSummary = TokenUsage
export type ApprovalRow = z.infer<typeof ApprovalRowSchema>

export type {
  AssistantMessageDeltaEvent,
  AssistantMessageEvent,
  AssistantMessageStartedEvent,
  AnswerDocumentEvent,
  ArtifactEvent,
  ArtifactPayload,
  ContextWindowUsageEvent,
  EvidenceFrontierUpdatedEvent,
  FinancialMissionUpdatedEvent,
  ProvenanceLocator,
  ProvenanceRecord,
  ReasoningDeltaEvent,
  ReasoningWindowCompletedEvent,
  ReasoningWindowStartedEvent,
  RetrievalEvent,
  RetrievalItem,
  RunCompletedEvent,
  RunInterruptedEvent,
  RunError,
  RunFailedEvent,
  RunOutput,
  RunStartedEvent,
  StreamErrorEvent,
  RuntimeEnvelope,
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
  RuntimeEventHandlers,
} from '@vestry/runtime-contracts'

// Runtime consumers need these schemas/functions as ESM values, not only their
// inferred TypeScript types.
export {
  AttributedArtifactEnvelopeSchema,
  ArtifactPayloadListSchema,
  ArtifactPayloadSchema,
  normalizeToolDisplay,
  parseArtifactPayloadsForAnswer,
  parseRuntimeStreamEvent,
  RuntimeStreamEventSchema,
  safeParseRuntimeStreamEvent,
  ToolDisplayPayloadSchema,
  ToolExecutionGroupSchema,
} from '@vestry/runtime-contracts'
