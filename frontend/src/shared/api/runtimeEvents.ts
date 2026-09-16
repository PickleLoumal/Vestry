import { z } from 'zod'

import {
  FinancialMissionEdgeSchema,
  FinancialMissionNodeSchema,
  FinancialMissionRecordSchema,
  FinancialMissionResourceSchema,
} from '@/features/missions/contracts'
import {
  AnswerDocumentSchema,
  AttributedAnswerSchema,
  AttributionGraphSnapshotSchema,
  AttributionIssueSchema,
  MaterializedToolEvidenceSchema,
} from './attribution'

type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue }

const JsonValueSchema: z.ZodType<JsonValue> = z.lazy(() =>
  z.union([
    z.string(),
    z.number(),
    z.boolean(),
    z.null(),
    z.array(JsonValueSchema),
    z.record(JsonValueSchema),
  ])
)

const JsonObjectSchema = z.record(JsonValueSchema)
const NonBlankStringSchema = z
  .string()
  .min(1)
  .refine((value) => value.trim().length > 0, 'Expected non-whitespace text')

const RuntimeEventBaseSchema = z.object({
  run_id: z.string().min(1),
  sequence: z.number().int().min(0),
  node: z.string().nullable().optional().default(null),
})

export const ProvenanceLocatorSchema = z.object({
  uri: z.string().nullable().optional().default(null),
  path: z.string().nullable().optional().default(null),
  record_key: z.string().nullable().optional().default(null),
  start_char: z.number().int().min(0).nullable().optional().default(null),
  end_char: z.number().int().min(0).nullable().optional().default(null),
})

export const ProvenanceRecordSchema = z.object({
  provenance_id: z.string().min(1),
  source_kind: z.enum([
    'ledger',
    'tool',
    'memory',
    'document',
    'web',
    'market',
    'user',
    'system',
    'derived',
  ]),
  title: z.string().min(1),
  snippet: z.string().nullable().optional().default(null),
  locator: ProvenanceLocatorSchema.nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({}),
})

export const ArtifactPayloadSchema = z
  .object({
    artifact_id: z.string().min(1),
    kind: z.enum(['table', 'chart', 'json', 'markdown', 'text', 'formula', 'timeseries', 'other']),
    title: z.string().nullable().optional().default(null),
    mime_type: z.string().min(1),
    data: JsonValueSchema,
    source_ids: z.array(z.string().min(1)).default([]),
    metadata: JsonObjectSchema.optional().default({}),
  })
  .strict()

export const RetrievalItemSchema = z.object({
  provenance: ProvenanceRecordSchema,
  score: z.number().min(0).max(1).nullable().optional().default(null),
})

export const TokenUsageSchema = z.object({
  input_tokens: z.number().default(0),
  cached_input_tokens: z.number().default(0),
  output_tokens: z.number().default(0),
  reasoning_tokens: z.number().default(0),
})

export const ProviderAttemptSummarySchema = z
  .object({
    started: z.number().int().min(0).default(0),
    completed: z.number().int().min(0).default(0),
    failed: z.number().int().min(0).default(0),
    cancelled: z.number().int().min(0).default(0),
    retried: z.number().int().min(0).default(0),
    in_flight: z.number().int().min(0).default(0),
    usage_reported_attempts: z.number().int().min(0).default(0),
    usage_missing_attempts: z.number().int().min(0).default(0),
    unknown_usage_attempts: z.number().int().min(0).default(0),
    usage: TokenUsageSchema.default({}),
    provider_usage_evaluable: z.boolean().default(false),
  })
  .strict()
  .superRefine((attempts, ctx) => {
    const terminal = attempts.completed + attempts.failed + attempts.cancelled
    if (terminal + attempts.in_flight !== attempts.started) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'Provider attempt terminals plus in_flight must equal started',
        path: ['started'],
      })
    }
    if (attempts.retried > attempts.failed + attempts.cancelled) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'Retried attempts require a failed or cancelled terminal',
        path: ['retried'],
      })
    }
    if (attempts.usage_reported_attempts + attempts.usage_missing_attempts !== attempts.completed) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'Every completed attempt must reconcile provider usage',
        path: ['usage_reported_attempts'],
      })
    }
    if (attempts.unknown_usage_attempts !== attempts.failed + attempts.cancelled) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'Every failed or cancelled attempt has unknown provider usage',
        path: ['unknown_usage_attempts'],
      })
    }
    const expectedEvaluable = Boolean(
      attempts.started &&
        attempts.in_flight === 0 &&
        attempts.completed === attempts.started &&
        attempts.usage_reported_attempts === attempts.started &&
        attempts.usage_missing_attempts === 0 &&
        attempts.unknown_usage_attempts === 0 &&
        attempts.failed === 0 &&
        attempts.cancelled === 0 &&
        attempts.retried === 0
    )
    if (attempts.provider_usage_evaluable !== expectedEvaluable) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'provider_usage_evaluable does not match provider attempt evidence',
        path: ['provider_usage_evaluable'],
      })
    }
  })
  .default({})

export const RunOutputSchema = z
  .object({
    document: AnswerDocumentSchema,
    attribution: AttributionGraphSnapshotSchema,
    artifacts: z.array(ArtifactPayloadSchema).default([]),
    usage: TokenUsageSchema.nullable().optional().default(null),
    duration_ms: z.number().int().min(0).nullable().optional().default(null),
    provider_model: z.string().nullable().optional().default(null),
    provider_attempts: ProviderAttemptSummarySchema,
  })
  .strict()
  .superRefine((output, ctx) => {
    const parsed = AttributedAnswerSchema.safeParse({
      document: output.document,
      attribution: output.attribution,
    })
    if (!parsed.success) {
      for (const issue of parsed.error.issues) {
        ctx.addIssue({ ...issue, path: issue.path })
      }
    }
    const sourceIds = new Set(output.attribution.sources.map((source) => source.source_id))
    for (const [artifactIndex, artifact] of output.artifacts.entries()) {
      for (const [sourceIndex, sourceId] of artifact.source_ids.entries()) {
        if (!sourceIds.has(sourceId)) {
          ctx.addIssue({
            code: z.ZodIssueCode.custom,
            message: `Artifact "${artifact.artifact_id}" references unknown source "${sourceId}"`,
            path: ['artifacts', artifactIndex, 'source_ids', sourceIndex],
          })
        }
      }
    }
  })

export const RunErrorSchema = z.object({
  code: z.string().nullable().optional().default(null),
  message: z.string().min(1),
  retryable: z.boolean().default(false),
  details: JsonObjectSchema.optional().default({}),
})

export const RunStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_started'),
  input: NonBlankStringSchema,
  thread_id: z.string().nullable().optional().default(null),
  assistant_id: z.string().nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({}),
}).strict()

export const WorkUpdateEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('work_update'),
  item_id: z.string().min(1),
  provider_turn: z.number().int().min(0),
  state: z.literal('working').default('working'),
  label_key: z.literal('working').default('working'),
  related_call_ids: z.array(z.string().min(1)).default([]),
  source: z.literal('runtime_policy').default('runtime_policy'),
})

export const WebSearchActivitySourceSchema = z
  .object({
    url: NonBlankStringSchema,
    title: NonBlankStringSchema.nullable().optional().default(null),
    published_at: NonBlankStringSchema.nullable().optional().default(null),
    source: NonBlankStringSchema.nullable().optional().default(null),
  })
  .strict()

export const WebSearchActivityDetailsSchema = z
  .object({
    schema_version: z.literal(1),
    action: z
      .enum(['search', 'open_page', 'find_in_page', 'other'])
      .nullable()
      .optional()
      .default(null),
    query: NonBlankStringSchema.nullable().optional().default(null),
    queries: z.array(NonBlankStringSchema).default([]),
    url: NonBlankStringSchema.nullable().optional().default(null),
    pattern: NonBlankStringSchema.nullable().optional().default(null),
    sources: z.array(WebSearchActivitySourceSchema).default([]),
    error: NonBlankStringSchema.nullable().optional().default(null),
  })
  .strict()

export const WorkActivityEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('work_activity'),
  item_id: z.string().min(1),
  activity_key: z.enum([
    'preparing',
    'reviewing_context',
    'matching_capabilities',
    'assembling_context',
    'preparing_verification',
    'starting_analysis',
    'context_compaction',
    'web_search',
  ]),
  status: z.enum(['started', 'completed', 'failed']),
  duration_ms: z.number().int().min(0).nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({}),
  details: WebSearchActivityDetailsSchema.nullable().optional().default(null),
  source: z.literal('orchestrator').default('orchestrator'),
})

export const ContextWindowUsageEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('context_window_usage'),
  active_context_tokens: z.number().int().min(0),
  model_context_window: z.number().int().positive(),
  provider_model: z.string().min(1),
  source: z.enum(['provider', 'compaction']),
})

export const RetrievalEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('retrieval'),
  source: z.enum([
    'memory',
    'knowledge',
    'success_cases',
    'domain_knowledge',
    'web',
    'market',
    'ledger',
    'skill',
    'other',
  ]),
  query: z.string().min(1),
  items: z.array(RetrievalItemSchema).default([]),
  duration_ms: z.number().int().min(0).nullable().optional().default(null),
})

export const ToolArtifactRefSchema = z.object({
  reference_id: z.string().min(1),
  summary: z.string().nullable().optional().default(null),
  reference_kind: z.enum(['json_ref', 'text_ref']).nullable().optional().default(null),
  fetch_tool_name: z.string().nullable().optional().default(null),
})

const ToolDisplayBaseShape = {
  user_facing_name: z.string().min(1),
  group: z.string().min(1),
  collapse_kind: z.enum(['default', 'search', 'read', 'list', 'skill']).default('default'),
  result_kind: z
    .enum(['text', 'metric', 'table', 'document', 'artifact_ref', 'approval'])
    .default('text'),
  transparent_wrapper: z.boolean().default(false),
  render_grouped: z.boolean().default(false),
  hidden: z.boolean().default(false),
  state: z.enum(['running', 'success', 'error', 'pending', 'ask', 'allow', 'deny', 'passthrough']),
  label: z.string().nullable().optional().default(null),
  tag: z.string().nullable().optional().default(null),
  artifact_ref: ToolArtifactRefSchema.nullable().optional().default(null),
} satisfies z.ZodRawShape

const ToolCapabilityKindSchema = z.enum([
  'skill',
  'read',
  'search',
  'command',
  'analysis',
  'action',
])
const ToolInteractionKindSchema = z.enum(['none', 'question', 'permission', 'proposal'])
const ToolSurfaceSchema = z.enum(['work', 'interaction', 'answer_body'])

/** Current display contract; semantic ownership and surfaces are mandatory. */
export const ToolDisplayPayloadSchema = z
  .object({
    schema_version: z.literal(2),
    ...ToolDisplayBaseShape,
    capability_kind: ToolCapabilityKindSchema,
    interaction_kind: ToolInteractionKindSchema,
    activity_surface: ToolSurfaceSchema,
    result_surface: ToolSurfaceSchema,
  })
  .passthrough()

export const normalizeToolDisplay = (value: unknown): NormalizedToolDisplay | null => {
  const parsed = ToolDisplayPayloadSchema.safeParse(value)
  return parsed.success ? parsed.data : null
}

export const ToolExecutionGroupSchema = z
  .object({
    id: z.string().min(1),
    mode: z.enum(['parallel', 'sequential']),
    index: z.number().int().min(0),
    size: z.number().int().min(1),
  })
  .refine((group) => group.index < group.size, {
    message: 'execution group index must be smaller than size',
    path: ['index'],
  })

export const ToolCallEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('tool_call'),
  call_id: z.string().min(1),
  tool_name: z.string().min(1),
  item_id: z.string().min(1).nullable().optional().default(null),
  output_index: z.number().int().min(0).nullable().optional().default(null),
  provider_turn: z.number().int().min(0).nullable().optional().default(null),
  arguments: JsonObjectSchema.optional().default({}),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
  execution_group: ToolExecutionGroupSchema.nullable().optional().default(null),
})

export const ToolPermissionRequestEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('tool_permission_request'),
  call_id: z.string().min(1),
  tool_name: z.string().min(1),
  item_id: z.string().min(1).nullable().optional().default(null),
  output_index: z.number().int().min(0).nullable().optional().default(null),
  provider_turn: z.number().int().min(0).nullable().optional().default(null),
  arguments: JsonObjectSchema.optional().default({}),
  reason: z.string().nullable().optional().default(null),
  matched_rule: z.string().nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
})

export const ToolPermissionResolvedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('tool_permission_resolved'),
  call_id: z.string().min(1),
  tool_name: z.string().min(1),
  item_id: z.string().min(1).nullable().optional().default(null),
  output_index: z.number().int().min(0).nullable().optional().default(null),
  provider_turn: z.number().int().min(0).nullable().optional().default(null),
  decision: z.enum(['allow', 'ask', 'deny', 'passthrough']),
  answers: z.record(z.string()).nullable().optional().default(null),
  reason: z.string().nullable().optional().default(null),
  matched_rule: z.string().nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
})

export const ToolInvocationOutcomeSchema = z.object({
  schema_version: z.literal(1),
  kind: z.enum([
    'succeeded',
    'blocked',
    'deferred',
    'input_rejected',
    'preparation_failed',
    'handler_failed',
    'output_rejected',
    'dependency_unavailable',
    'timed_out',
    'cancelled',
    'execution_uncertain',
    'publication_suppressed',
  ]),
  execution_state: z.enum(['not_started', 'started', 'completed', 'uncertain']),
  side_effect_state: z.enum(['none', 'possible', 'uncertain']),
  publication_state: z.enum(['published', 'suppressed']),
  response_action: z.enum([
    'continue',
    'repair_call',
    'continue_without_result',
    'retry_runtime',
    'reconcile',
  ]),
  error_code: z.string().nullable().optional().default(null),
})

export const ToolResultEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('tool_result'),
  call_id: z.string().min(1),
  tool_name: z.string().min(1),
  item_id: z.string().min(1).nullable().optional().default(null),
  output_index: z.number().int().min(0).nullable().optional().default(null),
  provider_turn: z.number().int().min(0).nullable().optional().default(null),
  status: z.enum(['success', 'error']),
  outcome: ToolInvocationOutcomeSchema.nullable().optional().default(null),
  summary: z.string().nullable().optional().default(null),
  output: JsonValueSchema.nullable().optional().default(null),
  artifacts: z.array(ArtifactPayloadSchema).default([]),
  duration_ms: z.number().int().min(0).nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
  execution_group: ToolExecutionGroupSchema.nullable().optional().default(null),
})

export const EvidenceFrontierUpdatedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('evidence_frontier_updated'),
  frontier_version: z.number().int().min(0),
  frontier_size: z.number().int().min(0),
  snapshot_hash: z.string().regex(/^[a-f0-9]{64}$/),
  cause_call_id: z.string().min(1),
  added: z.array(MaterializedToolEvidenceSchema).default([]),
  proof_status: z.enum(['pending', 'available', 'missing']),
  proof_attempts: z.number().int().min(0).default(0),
  proof_error_type: z.string().min(1).nullable().optional().default(null),
})

export const FinancialMissionUpdatedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('financial_mission_updated'),
  mission: z
    .object({
      mission: FinancialMissionRecordSchema,
      nodes: z.array(FinancialMissionNodeSchema),
      edges: z.array(FinancialMissionEdgeSchema),
      resources: z.array(FinancialMissionResourceSchema),
    })
    .strict(),
  cause_call_id: z.string().min(1).nullable().optional().default(null),
})

export const VerificationEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('verification'),
  verifier: z.string().default('guardian'),
  status: z.enum(['passed', 'flagged', 'failed']),
  summary: z.string().min(1),
  graph_hash: z.string().regex(/^[a-f0-9]{64}$/),
  issues: z.array(AttributionIssueSchema).default([]),
  checked_claim_count: z.number().int().min(0),
  checked_mention_count: z.number().int().min(0),
  checked_formula_count: z.number().int().min(0),
  checked_citation_group_count: z.number().int().min(0).default(0),
})

export const ReasoningWindowStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('reasoning_window_started'),
  window_id: z.string().min(1),
  provider_turn: z.number().int().min(0),
  provider_response_id: z.string().min(1).nullable().optional().default(null),
  requested_effort: z.string().min(1).nullable().optional().default(null),
  effective_effort: z.string().min(1).nullable().optional().default(null),
})

export const ReasoningDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('reasoning_delta'),
  window_id: z.string().min(1),
  provider_turn: z.number().int().min(0),
  provider_response_id: z.string().min(1).nullable().optional().default(null),
  chunk_seq: z.number().int().min(0),
  delta: z.string(),
  elapsed_ms: z.number().int().min(0).nullable().optional().default(null),
})

export const ReasoningWindowCompletedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('reasoning_window_completed'),
  window_id: z.string().min(1),
  provider_turn: z.number().int().min(0),
  provider_response_id: z.string().min(1).nullable().optional().default(null),
  duration_ms: z.number().int().min(0),
  reasoning_tokens: z.number().int().min(0).default(0),
  finish_reason: z.string().min(1).nullable().optional().default(null),
  status: z.enum(['completed', 'truncated', 'error', 'cancelled']),
})

/** Lifecycle start for one user-visible commentary item. */
export const AssistantMessageStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('assistant_message_started'),
  item_id: z.string().min(1),
  phase: z.enum(['commentary', 'final_answer']),
  output_index: z.number().int().min(0),
})

/** Incremental, whitespace-preserving text for one assistant-message item. */
export const AssistantMessageDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('assistant_message_delta'),
  item_id: z.string().min(1),
  phase: z.enum(['commentary', 'final_answer']),
  output_index: z.number().int().min(0),
  delta: z.string(),
})

/** A completed Codex-compatible assistant-message item. */
export const AssistantMessageEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('assistant_message'),
  item_id: z.string().min(1),
  phase: z.enum(['commentary', 'final_answer']),
  status: z.enum(['completed', 'retracted']).default('completed'),
  output_index: z.number().int().min(0).default(0),
  text: NonBlankStringSchema,
})

export const FinalResponseIdentitySchema = z
  .object({
    response_id: z.string().min(1).nullable(),
    item_id: z.string().min(1),
    output_index: z.number().int().min(0),
    provider_turn: z.number().int().min(0),
    phase: z.literal('final_answer'),
  })
  .strict()

export const AnswerDocumentEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('answer_document'),
  document: AnswerDocumentSchema,
  attribution: AttributionGraphSnapshotSchema,
  final_response_identity: FinalResponseIdentitySchema,
})

export const ArtifactEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('artifact'),
  artifact: ArtifactPayloadSchema,
})

export const RunCompletedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_completed'),
  output: RunOutputSchema,
  final_response_identity: FinalResponseIdentitySchema,
})

export const RunInterruptedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_interrupted'),
  reason: z.enum(['interrupted', 'server_restart']),
  usage: TokenUsageSchema.nullable().optional().default(null),
  provider_model: z.string().nullable().optional().default(null),
  provider_attempts: ProviderAttemptSummarySchema,
})

export const RunFailedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_failed'),
  error: RunErrorSchema,
  usage: TokenUsageSchema.nullable().optional().default(null),
  provider_model: z.string().nullable().optional().default(null),
  provider_attempts: ProviderAttemptSummarySchema,
})

export const RuntimeStreamEventSchema = z.discriminatedUnion('event', [
  RunStartedEventSchema,
  WorkUpdateEventSchema,
  WorkActivityEventSchema,
  ContextWindowUsageEventSchema,
  RetrievalEventSchema,
  ToolCallEventSchema,
  ToolPermissionRequestEventSchema,
  ToolPermissionResolvedEventSchema,
  ToolResultEventSchema,
  EvidenceFrontierUpdatedEventSchema,
  FinancialMissionUpdatedEventSchema,
  VerificationEventSchema,
  ReasoningWindowStartedEventSchema,
  ReasoningDeltaEventSchema,
  ReasoningWindowCompletedEventSchema,
  AssistantMessageStartedEventSchema,
  AssistantMessageDeltaEventSchema,
  AssistantMessageEventSchema,
  AnswerDocumentEventSchema,
  ArtifactEventSchema,
  RunCompletedEventSchema,
  RunInterruptedEventSchema,
  RunFailedEventSchema,
])

const validateRuntimeEventLinkage = (event: RuntimeStreamEvent): RuntimeStreamEvent => {
  let issues: z.ZodIssue[] = []

  switch (event.event) {
    case 'work_activity': {
      if (event.activity_key === 'web_search' && event.details === null) {
        issues.push({
          code: z.ZodIssueCode.custom,
          message: 'web_search work activity requires typed details',
          path: ['details'],
        })
      } else if (event.activity_key !== 'web_search' && event.details !== null) {
        issues.push({
          code: z.ZodIssueCode.custom,
          message: 'typed search details belong only to web_search activity',
          path: ['details'],
        })
      }
      break
    }
    case 'tool_result': {
      if (event.outcome) {
        const expectedStatus = event.outcome.kind === 'succeeded' ? 'success' : 'error'
        if (event.status !== expectedStatus) {
          issues.push({
            code: z.ZodIssueCode.custom,
            message: 'Tool result status must match its typed outcome',
            path: ['status'],
          })
        }
      }
      break
    }
    case 'evidence_frontier_updated': {
      if (event.frontier_version !== event.sequence) {
        issues.push({
          code: z.ZodIssueCode.custom,
          message: 'Evidence frontier version must equal its run sequence',
          path: ['frontier_version'],
        })
      }
      if (event.proof_status === 'pending' && event.proof_attempts !== 0) {
        issues.push({
          code: z.ZodIssueCode.custom,
          message: 'Pending evidence proof cannot report completed attempts',
          path: ['proof_attempts'],
        })
      }
      if (event.proof_status !== 'missing' && event.proof_error_type !== null) {
        issues.push({
          code: z.ZodIssueCode.custom,
          message: 'Proof error type belongs only to missing evidence proofs',
          path: ['proof_error_type'],
        })
      }
      break
    }
    case 'answer_document': {
      const parsed = AttributedAnswerSchema.safeParse({
        document: event.document,
        attribution: event.attribution,
      })
      if (!parsed.success) issues = parsed.error.issues
      if (event.run_id !== event.attribution.run_id) {
        issues.push({
          code: z.ZodIssueCode.custom,
          message: 'Answer document run_id differs from attribution run_id',
          path: ['attribution', 'run_id'],
        })
      }
      break
    }
    case 'run_completed': {
      if (event.run_id !== event.output.attribution.run_id) {
        issues.push({
          code: z.ZodIssueCode.custom,
          message: 'Run completion run_id differs from attribution run_id',
          path: ['output', 'attribution', 'run_id'],
        })
      }
      break
    }
    default:
      break
  }

  if (issues.length > 0) {
    throw new z.ZodError(issues)
  }

  return event
}

export const safeParseRuntimeStreamEvent = (
  value: unknown
): { success: true; data: RuntimeStreamEvent } | { success: false; error: z.ZodError } => {
  const parsed = RuntimeStreamEventSchema.safeParse(value)
  if (!parsed.success) return parsed
  try {
    return { success: true, data: validateRuntimeEventLinkage(parsed.data) }
  } catch (error) {
    if (error instanceof z.ZodError) return { success: false, error }
    throw error
  }
}

export const parseRuntimeStreamEvent = (value: unknown): RuntimeStreamEvent => {
  const parsed = safeParseRuntimeStreamEvent(value)
  if (!parsed.success) throw parsed.error
  return parsed.data
}

export type RunStartedEvent = z.infer<typeof RunStartedEventSchema>
export type WorkUpdateEvent = z.infer<typeof WorkUpdateEventSchema>
export type WebSearchActivitySource = z.infer<typeof WebSearchActivitySourceSchema>
export type WebSearchActivityDetails = z.infer<typeof WebSearchActivityDetailsSchema>
export type WorkActivityEvent = z.infer<typeof WorkActivityEventSchema>
export type ContextWindowUsageEvent = z.infer<typeof ContextWindowUsageEventSchema>
export type RetrievalEvent = z.infer<typeof RetrievalEventSchema>
export type ToolCallEvent = z.infer<typeof ToolCallEventSchema>
export type ToolPermissionRequestEvent = z.infer<typeof ToolPermissionRequestEventSchema>
export type ToolPermissionResolvedEvent = z.infer<typeof ToolPermissionResolvedEventSchema>
export type ToolResultEvent = z.infer<typeof ToolResultEventSchema>
export type EvidenceFrontierUpdatedEvent = z.infer<typeof EvidenceFrontierUpdatedEventSchema>
export type FinancialMissionUpdatedEvent = z.infer<typeof FinancialMissionUpdatedEventSchema>
export type VerificationEvent = z.infer<typeof VerificationEventSchema>
export type ReasoningWindowStartedEvent = z.infer<typeof ReasoningWindowStartedEventSchema>
export type ReasoningDeltaEvent = z.infer<typeof ReasoningDeltaEventSchema>
export type ReasoningWindowCompletedEvent = z.infer<typeof ReasoningWindowCompletedEventSchema>
export type AssistantMessageStartedEvent = z.infer<typeof AssistantMessageStartedEventSchema>
export type AssistantMessageDeltaEvent = z.infer<typeof AssistantMessageDeltaEventSchema>
export type AssistantMessageEvent = z.infer<typeof AssistantMessageEventSchema>
export type AnswerDocumentEvent = z.infer<typeof AnswerDocumentEventSchema>
export type ArtifactEvent = z.infer<typeof ArtifactEventSchema>
export type RunCompletedEvent = z.infer<typeof RunCompletedEventSchema>
export type RunInterruptedEvent = z.infer<typeof RunInterruptedEventSchema>
export type RunFailedEvent = z.infer<typeof RunFailedEventSchema>
export type RuntimeStreamEvent = z.infer<typeof RuntimeStreamEventSchema>

/**
 * WS transport envelope (VES-168 event-sourcing). Pairs the session-monotonic
 * `global_seq` cursor with the runtime event so downstream projectors can
 * dedup idempotently across replay→live boundaries.
 */
export interface RuntimeEnvelope {
  globalSeq: number
  event: RuntimeStreamEvent
}
export type ProvenanceLocator = z.infer<typeof ProvenanceLocatorSchema>
export type ProvenanceRecord = z.infer<typeof ProvenanceRecordSchema>
export type ArtifactPayload = z.infer<typeof ArtifactPayloadSchema>
export type ToolDisplayPayload = z.infer<typeof ToolDisplayPayloadSchema>
export type ToolCapabilityKind = z.infer<typeof ToolCapabilityKindSchema>
export type ToolInteractionKind = z.infer<typeof ToolInteractionKindSchema>
export type ToolSurface = z.infer<typeof ToolSurfaceSchema>
export type NormalizedToolDisplay = ToolDisplayPayload
export type ToolExecutionGroup = z.infer<typeof ToolExecutionGroupSchema>
export type RetrievalItem = z.infer<typeof RetrievalItemSchema>
export type TokenUsage = z.infer<typeof TokenUsageSchema>
export type RunOutput = z.infer<typeof RunOutputSchema>
export type RunError = z.infer<typeof RunErrorSchema>

export interface RuntimeEventHandlers {
  onRunStarted?: (payload: RunStartedEvent) => void
  onWorkUpdate?: (payload: WorkUpdateEvent) => void
  onWorkActivity?: (payload: WorkActivityEvent) => void
  onContextWindowUsage?: (payload: ContextWindowUsageEvent) => void
  onRetrieval?: (payload: RetrievalEvent) => void
  onToolCall?: (payload: ToolCallEvent) => void
  onToolPermissionRequest?: (payload: ToolPermissionRequestEvent) => void
  onToolPermissionResolved?: (payload: ToolPermissionResolvedEvent) => void
  onToolResult?: (payload: ToolResultEvent) => void
  onEvidenceFrontierUpdated?: (payload: EvidenceFrontierUpdatedEvent) => void
  onFinancialMissionUpdated?: (payload: FinancialMissionUpdatedEvent) => void
  onVerification?: (payload: VerificationEvent) => void
  onReasoningWindowStarted?: (payload: ReasoningWindowStartedEvent) => void
  /** Incremental provider reasoning text delta. */
  onReasoningDelta?: (payload: ReasoningDeltaEvent) => void
  onReasoningWindowCompleted?: (payload: ReasoningWindowCompletedEvent) => void
  onAssistantMessageStarted?: (payload: AssistantMessageStartedEvent) => void
  onAssistantMessageDelta?: (payload: AssistantMessageDeltaEvent) => void
  onAssistantMessage?: (payload: AssistantMessageEvent) => void
  onAnswerDocument?: (payload: AnswerDocumentEvent) => void
  onArtifact?: (payload: ArtifactEvent) => void
  onRunCompleted?: (payload: RunCompletedEvent) => void
  onRunInterrupted?: (payload: RunInterruptedEvent) => void
  onRunFailed?: (payload: RunFailedEvent) => void
  onEvent?: (event: RuntimeStreamEvent) => void
}
