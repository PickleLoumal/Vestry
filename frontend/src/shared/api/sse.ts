import { z } from 'zod'

import {
  AnswerDocumentSchema,
  AttributedAnswerSchema,
  AttributionGraphSnapshotSchema,
  AttributionIssueSchema,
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
  ]),
  status: z.enum(['started', 'completed']),
  duration_ms: z.number().int().min(0).nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({}),
  source: z.literal('orchestrator').default('orchestrator'),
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
  reason: z.string().nullable().optional().default(null),
  matched_rule: z.string().nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
})

export const ToolResultEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('tool_result'),
  call_id: z.string().min(1),
  tool_name: z.string().min(1),
  item_id: z.string().min(1).nullable().optional().default(null),
  output_index: z.number().int().min(0).nullable().optional().default(null),
  provider_turn: z.number().int().min(0).nullable().optional().default(null),
  status: z.enum(['success', 'error']),
  summary: z.string().nullable().optional().default(null),
  output: JsonValueSchema.nullable().optional().default(null),
  artifacts: z.array(ArtifactPayloadSchema).default([]),
  duration_ms: z.number().int().min(0).nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
  execution_group: ToolExecutionGroupSchema.nullable().optional().default(null),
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
  phase: z.literal('commentary'),
  output_index: z.number().int().min(0),
})

/** Incremental, whitespace-preserving text for one commentary item. */
export const AssistantMessageDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('assistant_message_delta'),
  item_id: z.string().min(1),
  phase: z.literal('commentary'),
  output_index: z.number().int().min(0),
  delta: z.string(),
})

/** A completed, user-visible assistant item emitted between tool batches. */
export const AssistantMessageEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('assistant_message'),
  item_id: z.string().min(1),
  phase: z.literal('commentary'),
  output_index: z.number().int().min(0).default(0),
  text: NonBlankStringSchema,
})

export const AnswerPreviewDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('answer_preview_delta'),
  delta: z.string().min(1),
})

export const AnswerPreviewRetractEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('answer_preview_retract'),
  chars: z.number().int().positive(),
})

export const AnswerPreviewResetEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('answer_preview_reset'),
})

export const AnswerDocumentEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('answer_document'),
  document: AnswerDocumentSchema,
  attribution: AttributionGraphSnapshotSchema,
})

export const ArtifactEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('artifact'),
  artifact: ArtifactPayloadSchema,
})

export const RunCompletedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_completed'),
  output: RunOutputSchema,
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
  RetrievalEventSchema,
  ToolCallEventSchema,
  ToolPermissionRequestEventSchema,
  ToolPermissionResolvedEventSchema,
  ToolResultEventSchema,
  VerificationEventSchema,
  ReasoningWindowStartedEventSchema,
  ReasoningDeltaEventSchema,
  ReasoningWindowCompletedEventSchema,
  AssistantMessageStartedEventSchema,
  AssistantMessageDeltaEventSchema,
  AssistantMessageEventSchema,
  AnswerPreviewDeltaEventSchema,
  AnswerPreviewRetractEventSchema,
  AnswerPreviewResetEventSchema,
  AnswerDocumentEventSchema,
  ArtifactEventSchema,
  RunCompletedEventSchema,
  RunFailedEventSchema,
])

const validateRuntimeEventLinkage = (event: RuntimeStreamEvent): RuntimeStreamEvent => {
  let issues: z.ZodIssue[] = []

  switch (event.event) {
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
export type WorkActivityEvent = z.infer<typeof WorkActivityEventSchema>
export type RetrievalEvent = z.infer<typeof RetrievalEventSchema>
export type ToolCallEvent = z.infer<typeof ToolCallEventSchema>
export type ToolPermissionRequestEvent = z.infer<typeof ToolPermissionRequestEventSchema>
export type ToolPermissionResolvedEvent = z.infer<typeof ToolPermissionResolvedEventSchema>
export type ToolResultEvent = z.infer<typeof ToolResultEventSchema>
export type VerificationEvent = z.infer<typeof VerificationEventSchema>
export type ReasoningWindowStartedEvent = z.infer<typeof ReasoningWindowStartedEventSchema>
export type ReasoningDeltaEvent = z.infer<typeof ReasoningDeltaEventSchema>
export type ReasoningWindowCompletedEvent = z.infer<typeof ReasoningWindowCompletedEventSchema>
export type AssistantMessageStartedEvent = z.infer<typeof AssistantMessageStartedEventSchema>
export type AssistantMessageDeltaEvent = z.infer<typeof AssistantMessageDeltaEventSchema>
export type AssistantMessageEvent = z.infer<typeof AssistantMessageEventSchema>
export type AnswerPreviewDeltaEvent = z.infer<typeof AnswerPreviewDeltaEventSchema>
export type AnswerPreviewRetractEvent = z.infer<typeof AnswerPreviewRetractEventSchema>
export type AnswerPreviewResetEvent = z.infer<typeof AnswerPreviewResetEventSchema>
export type AnswerPreviewEvent =
  | AnswerPreviewDeltaEvent
  | AnswerPreviewRetractEvent
  | AnswerPreviewResetEvent
export type RealtimeRuntimeEvent =
  | AnswerPreviewEvent
  | ReasoningWindowStartedEvent
  | ReasoningDeltaEvent
  | ReasoningWindowCompletedEvent
export type AnswerDocumentEvent = z.infer<typeof AnswerDocumentEventSchema>
export type ArtifactEvent = z.infer<typeof ArtifactEventSchema>
export type RunCompletedEvent = z.infer<typeof RunCompletedEventSchema>
export type RunFailedEvent = z.infer<typeof RunFailedEventSchema>
export type RuntimeStreamEvent = z.infer<typeof RuntimeStreamEventSchema>
export type AnalysisSseEvent = RuntimeStreamEvent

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

export interface SseParserOptions {
  onRunStarted?: (payload: RunStartedEvent) => void
  onWorkUpdate?: (payload: WorkUpdateEvent) => void
  onWorkActivity?: (payload: WorkActivityEvent) => void
  onRetrieval?: (payload: RetrievalEvent) => void
  onToolCall?: (payload: ToolCallEvent) => void
  onToolPermissionRequest?: (payload: ToolPermissionRequestEvent) => void
  onToolPermissionResolved?: (payload: ToolPermissionResolvedEvent) => void
  onToolResult?: (payload: ToolResultEvent) => void
  onVerification?: (payload: VerificationEvent) => void
  onReasoningWindowStarted?: (payload: ReasoningWindowStartedEvent) => void
  /** Incremental provider reasoning text delta. */
  onReasoningDelta?: (payload: ReasoningDeltaEvent) => void
  onReasoningWindowCompleted?: (payload: ReasoningWindowCompletedEvent) => void
  onAssistantMessageStarted?: (payload: AssistantMessageStartedEvent) => void
  onAssistantMessageDelta?: (payload: AssistantMessageDeltaEvent) => void
  onAssistantMessage?: (payload: AssistantMessageEvent) => void
  onAnswerPreviewDelta?: (payload: AnswerPreviewDeltaEvent) => void
  onAnswerPreviewRetract?: (payload: AnswerPreviewRetractEvent) => void
  onAnswerPreviewReset?: (payload: AnswerPreviewResetEvent) => void
  onAnswerDocument?: (payload: AnswerDocumentEvent) => void
  onArtifact?: (payload: ArtifactEvent) => void
  onRunCompleted?: (payload: RunCompletedEvent) => void
  onRunFailed?: (payload: RunFailedEvent) => void
  onEvent?: (event: RuntimeStreamEvent) => void
  onValidationError?: (error: z.ZodError, rawFrame: string) => void
  throwOnValidationError?: boolean
}

const splitFrames = (buffer: string): { frames: string[]; remaining: string } => {
  const frames: string[] = []
  let normalized = buffer.replace(/\r\n/g, '\n')
  let separatorIndex = normalized.indexOf('\n\n')

  while (separatorIndex >= 0) {
    frames.push(normalized.slice(0, separatorIndex))
    normalized = normalized.slice(separatorIndex + 2)
    separatorIndex = normalized.indexOf('\n\n')
  }

  return {
    frames,
    remaining: normalized,
  }
}

const parseFrame = (rawFrame: string): { event: string; data: string } | null => {
  const lines = rawFrame
    .split('\n')
    .map((line) => line.trimEnd())
    .filter((line) => !line.startsWith(':'))

  if (lines.length === 0) {
    return null
  }

  let event = 'message'
  const dataLines: string[] = []

  for (const line of lines) {
    if (line.startsWith('event:')) {
      event = line.slice('event:'.length).trim()
      continue
    }

    if (line.startsWith('data:')) {
      dataLines.push(line.slice('data:'.length).trimStart())
    }
  }

  if (!dataLines.length) {
    return null
  }

  return {
    event,
    data: dataLines.join('\n'),
  }
}

const validateSseEvent = (event: string, payload: unknown): RuntimeStreamEvent | null => {
  const parsedEvent = parseRuntimeStreamEvent(payload)

  if (event && event !== parsedEvent.event) {
    if (import.meta.env?.DEV) {
      console.warn('[SseParser] Ignoring mismatched event frame:', event, parsedEvent.event)
    }
    return null
  }

  return parsedEvent
}

function processFrame(
  rawFrame: string,
  options: SseParserOptions,
  throwOnError: boolean,
  onValidationError?: (error: z.ZodError, rawFrame: string) => void
): void {
  const parsedFrame = parseFrame(rawFrame)

  if (!parsedFrame) {
    return
  }

  let parsedEvent: RuntimeStreamEvent | null = null

  try {
    const payload = JSON.parse(parsedFrame.data)
    parsedEvent = validateSseEvent(parsedFrame.event, payload)
  } catch (error) {
    if (error instanceof z.ZodError) {
      if (onValidationError) {
        onValidationError(error, rawFrame)
      } else if (import.meta.env?.DEV) {
        console.warn('[SseParser] Zod validation failed:', error.format(), '\nRaw:', rawFrame)
      }

      if (throwOnError) {
        throw error
      }
      return
    }

    if (import.meta.env?.DEV) {
      console.warn('[SseParser] Failed to parse SSE frame:', rawFrame, error)
    }

    if (throwOnError) {
      throw error
    }
  }

  if (!parsedEvent) {
    return
  }

  // Callback failures are runtime failures and must propagate to the caller.
  options.onEvent?.(parsedEvent)

  switch (parsedEvent.event) {
    case 'run_started':
      options.onRunStarted?.(parsedEvent)
      break
    case 'work_update':
      options.onWorkUpdate?.(parsedEvent)
      break
    case 'work_activity':
      options.onWorkActivity?.(parsedEvent)
      break
    case 'retrieval':
      options.onRetrieval?.(parsedEvent)
      break
    case 'tool_call':
      options.onToolCall?.(parsedEvent)
      break
    case 'tool_permission_request':
      options.onToolPermissionRequest?.(parsedEvent)
      break
    case 'tool_permission_resolved':
      options.onToolPermissionResolved?.(parsedEvent)
      break
    case 'tool_result':
      options.onToolResult?.(parsedEvent)
      break
    case 'verification':
      options.onVerification?.(parsedEvent)
      break
    case 'reasoning_window_started':
      options.onReasoningWindowStarted?.(parsedEvent)
      break
    case 'reasoning_delta':
      options.onReasoningDelta?.(parsedEvent)
      break
    case 'reasoning_window_completed':
      options.onReasoningWindowCompleted?.(parsedEvent)
      break
    case 'assistant_message_started':
      options.onAssistantMessageStarted?.(parsedEvent)
      break
    case 'assistant_message_delta':
      options.onAssistantMessageDelta?.(parsedEvent)
      break
    case 'assistant_message':
      options.onAssistantMessage?.(parsedEvent)
      break
    case 'answer_preview_delta':
      options.onAnswerPreviewDelta?.(parsedEvent)
      break
    case 'answer_preview_retract':
      options.onAnswerPreviewRetract?.(parsedEvent)
      break
    case 'answer_preview_reset':
      options.onAnswerPreviewReset?.(parsedEvent)
      break
    case 'answer_document':
      options.onAnswerDocument?.(parsedEvent)
      break
    case 'artifact':
      options.onArtifact?.(parsedEvent)
      break
    case 'run_completed':
      options.onRunCompleted?.(parsedEvent)
      break
    case 'run_failed':
      options.onRunFailed?.(parsedEvent)
      break
  }
}

export async function parseSseResponse(
  response: Response,
  options: SseParserOptions
): Promise<void> {
  const { onValidationError, throwOnValidationError = false } = options

  if (!response.ok) {
    throw new Error(`Stream request failed: ${response.status} ${response.statusText}`)
  }

  if (!response.body) {
    throw new Error('Response body is null')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()

      if (done) {
        buffer += decoder.decode()
        const { frames, remaining } = splitFrames(buffer)

        for (const frame of frames) {
          if (frame.trim()) {
            processFrame(frame, options, throwOnValidationError, onValidationError)
          }
        }

        if (remaining.trim()) {
          processFrame(remaining, options, throwOnValidationError, onValidationError)
        }

        break
      }

      buffer += decoder.decode(value, { stream: true })
      const { frames, remaining } = splitFrames(buffer)
      buffer = remaining

      for (const frame of frames) {
        if (frame.trim()) {
          processFrame(frame, options, throwOnValidationError, onValidationError)
        }
      }
    }
  } finally {
    reader.releaseLock()
  }
}
