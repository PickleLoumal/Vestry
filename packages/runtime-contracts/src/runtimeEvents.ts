import { GENUI_MIME, GenUiDocumentSchema } from './genui'
import { sha256 } from '@noble/hashes/sha256'
import { bytesToHex } from '@noble/hashes/utils'
import { z } from 'zod'

import {
  AnswerDocumentSchema,
  AttributedAnswerSchema,
  AttributionGraphSnapshotSchema,
  AttributionIssueSchema,
  MaterializedToolEvidenceSchema,
  collectDocumentReferences,
} from './attribution'
import { canonicalJsonBytes } from './canonicalJson'

const runtimeObject = <Shape extends z.ZodRawShape>(shape: Shape) => z.object(shape).strict()
const PreservedStringSchema = z.string()
const TrimmedStringSchema = z.string().trim()
const NonBlankStringSchema = TrimmedStringSchema.min(1)
const PreservedNonBlankStringSchema = PreservedStringSchema.min(1).refine(
  (value) => value.trim().length > 0,
  'Expected non-whitespace text'
)

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue }

const JsonValueSchema: z.ZodType<JsonValue> = z.lazy(() =>
  z.union([
    PreservedStringSchema,
    z.number().finite(),
    z.boolean(),
    z.null(),
    z.array(JsonValueSchema),
    z.record(z.string(), JsonValueSchema),
  ])
)

const JsonObjectSchema = z.record(z.string(), JsonValueSchema)
const RuntimeEventBaseSchema = runtimeObject({
  run_id: NonBlankStringSchema,
  sequence: z.number().int().min(0),
  node: TrimmedStringSchema.nullable().optional().default(null),
})

export const ProvenanceLocatorSchema = runtimeObject({
  uri: TrimmedStringSchema.nullable().optional().default(null),
  path: TrimmedStringSchema.nullable().optional().default(null),
  record_key: TrimmedStringSchema.nullable().optional().default(null),
  start_char: z.number().int().min(0).nullable().optional().default(null),
  end_char: z.number().int().min(0).nullable().optional().default(null),
}).superRefine((locator, ctx) => {
  if (
    locator.start_char !== null &&
    locator.end_char !== null &&
    locator.end_char < locator.start_char
  ) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      message: 'end_char must be greater than or equal to start_char',
      path: ['end_char'],
    })
  }
})

export const ProvenanceRecordSchema = runtimeObject({
  provenance_id: NonBlankStringSchema,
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
  title: NonBlankStringSchema,
  snippet: TrimmedStringSchema.nullable().optional().default(null),
  locator: ProvenanceLocatorSchema.nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({}),
})

export const ArtifactPayloadSchema = runtimeObject({
  schema_version: z.literal(2),
  artifact_id: NonBlankStringSchema,
  kind: z.enum([
    'table',
    'chart',
    'json',
    'markdown',
    'text',
    'formula',
    'timeseries',
    'document',
    'image',
    'file',
    'other',
  ]),
  name: NonBlankStringSchema,
  mime: NonBlankStringSchema,
  sha256: TrimmedStringSchema.regex(/^[a-f0-9]{64}$/),
  byte_length: z.number().int().min(0),
  content: z.discriminatedUnion('kind', [
    runtimeObject({ kind: z.literal('inline'), data: JsonValueSchema }),
    runtimeObject({
      kind: z.literal('stored'),
      href: TrimmedStringSchema.regex(
        /^\/agents\/sessions\/[^/?#]+\/analysis-artifacts\/[^/?#]+\/[^/?#]+\/[^/?#]+$/
      ),
    }),
  ]),
  source_ids: z.array(NonBlankStringSchema),
  evidence_ids: z.array(NonBlankStringSchema),
  derivation_ids: z.array(NonBlankStringSchema),
}).superRefine((artifact, ctx) => {
  if (artifact.mime === GENUI_MIME) {
    const result = artifact.content.kind === 'inline'
      ? GenUiDocumentSchema.safeParse(artifact.content.data)
      : null
    if (artifact.kind !== 'chart' || !result?.success) {
      ctx.addIssue({ code: 'custom', message: 'Invalid GenUI artifact', path: ['content'] })
    } else if (Object.values(result.data.datasets).some((dataset) =>
      dataset.points.some((point) => !artifact.evidence_ids.includes(point.evidence_id))
    )) {
      ctx.addIssue({ code: 'custom', message: 'GenUI datasets must be bound to artifact evidence', path: ['evidence_ids'] })
    }
  }
  for (const field of ['source_ids', 'evidence_ids', 'derivation_ids'] as const) {
    const seen = new Set<string>()
    for (const [index, id] of artifact[field].entries()) {
      if (seen.has(id)) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: `${field} must not contain duplicate ids`,
          path: [field, index],
        })
      }
      seen.add(id)
    }
  }
  if (artifact.content.kind === 'inline') {
    let encoded: Uint8Array
    try {
      encoded = canonicalJsonBytes(artifact.content.data)
    } catch (error) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: error instanceof Error ? error.message : 'Invalid inline artifact JSON',
        path: ['content', 'data'],
      })
      return
    }
    if (artifact.byte_length !== encoded.byteLength) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'inline artifact byte_length does not match content',
        path: ['byte_length'],
      })
    }
    if (artifact.sha256 !== bytesToHex(sha256(encoded))) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'inline artifact sha256 does not match content',
        path: ['sha256'],
      })
    }
  }
})

export const ArtifactPayloadListSchema = z
  .array(ArtifactPayloadSchema)
  .superRefine((artifacts, ctx) => {
    const seen = new Set<string>()
    for (const [index, artifact] of artifacts.entries()) {
      if (seen.has(artifact.artifact_id)) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: 'Artifact ids must be unique',
          path: [index, 'artifact_id'],
        })
      }
      seen.add(artifact.artifact_id)
    }
  })

export const RetrievalItemSchema = runtimeObject({
  provenance: ProvenanceRecordSchema,
  score: z.number().min(0).max(1).nullable().optional().default(null),
})

export const TokenUsageSchema = runtimeObject({
  input_tokens: z.number().int().min(0).default(0),
  cached_input_tokens: z.number().int().min(0).default(0),
  output_tokens: z.number().int().min(0).default(0),
  reasoning_tokens: z.number().int().min(0).default(0),
})

export const ProviderAttemptSummarySchema = runtimeObject({
  started: z.number().int().min(0).default(0),
  completed: z.number().int().min(0).default(0),
  failed: z.number().int().min(0).default(0),
  cancelled: z.number().int().min(0).default(0),
  retried: z.number().int().min(0).default(0),
  in_flight: z.number().int().min(0).default(0),
  usage_reported_attempts: z.number().int().min(0).default(0),
  usage_missing_attempts: z.number().int().min(0).default(0),
  unknown_usage_attempts: z.number().int().min(0).default(0),
  usage: TokenUsageSchema.prefault({}),
  provider_usage_evaluable: z.boolean().default(false),
})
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
  .prefault({})

type AttributedArtifactEnvelope = {
  document: z.infer<typeof AnswerDocumentSchema>
  attribution: z.infer<typeof AttributionGraphSnapshotSchema>
  artifacts: z.infer<typeof ArtifactPayloadListSchema>
}

const refineAttributedArtifactEnvelope = (
  output: AttributedArtifactEnvelope,
  ctx: z.RefinementCtx
): void => {
  const parsed = AttributedAnswerSchema.safeParse({
    document: output.document,
    attribution: output.attribution,
  })
  if (!parsed.success) {
    for (const issue of parsed.error.issues) ctx.addIssue({ ...issue, path: issue.path })
  }
  const sourceIds = new Set(output.attribution.sources.map((source) => source.source_id))
  const evidenceIds = new Set(output.attribution.evidence.map((evidence) => evidence.evidence_id))
  const derivationIds = new Set(output.attribution.formulas.map((formula) => formula.formula_id))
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
    for (const [evidenceIndex, evidenceId] of artifact.evidence_ids.entries()) {
      if (!evidenceIds.has(evidenceId)) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: `Artifact "${artifact.artifact_id}" references unknown evidence "${evidenceId}"`,
          path: ['artifacts', artifactIndex, 'evidence_ids', evidenceIndex],
        })
      }
    }
    for (const [derivationIndex, derivationId] of artifact.derivation_ids.entries()) {
      if (!derivationIds.has(derivationId)) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: `Artifact "${artifact.artifact_id}" references unknown derivation "${derivationId}"`,
          path: ['artifacts', artifactIndex, 'derivation_ids', derivationIndex],
        })
      }
    }
  }
  const availableArtifactIds = new Set(output.artifacts.map((artifact) => artifact.artifact_id))
  for (const artifactId of collectDocumentReferences(output.document).artifactIds) {
    if (!availableArtifactIds.has(artifactId)) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: `Answer document references missing artifact "${artifactId}"`,
        path: ['document', 'blocks'],
      })
    }
  }
}

export const AttributedArtifactEnvelopeSchema = runtimeObject({
  document: AnswerDocumentSchema,
  attribution: AttributionGraphSnapshotSchema,
  artifacts: ArtifactPayloadListSchema,
}).superRefine(refineAttributedArtifactEnvelope)

export const parseArtifactPayloadsForAnswer = (
  artifacts: unknown,
  answer: { document: unknown; attribution: unknown }
): z.infer<typeof ArtifactPayloadListSchema> =>
  AttributedArtifactEnvelopeSchema.parse({
    document: answer.document,
    attribution: answer.attribution,
    artifacts,
  }).artifacts

export const RunOutputSchema = runtimeObject({
  document: AnswerDocumentSchema,
  attribution: AttributionGraphSnapshotSchema,
  artifacts: ArtifactPayloadListSchema.default([]),
  usage: TokenUsageSchema.nullable().optional().default(null),
  duration_ms: z.number().int().min(0).nullable().optional().default(null),
  provider_model: TrimmedStringSchema.nullable().optional().default(null),
  provider_attempts: ProviderAttemptSummarySchema,
}).superRefine(refineAttributedArtifactEnvelope)

export const RunErrorSchema = runtimeObject({
  code: TrimmedStringSchema.nullable().optional().default(null),
  message: NonBlankStringSchema,
  retryable: z.boolean().default(false),
  details: JsonObjectSchema.optional().default({}),
})

export const RunStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_started'),
  input: PreservedNonBlankStringSchema,
  thread_id: TrimmedStringSchema.nullable().optional().default(null),
  assistant_id: TrimmedStringSchema.nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({}),
}).strict()

export const WorkUpdateEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('work_update'),
  item_id: NonBlankStringSchema,
  provider_turn: z.number().int().min(0),
  state: z.literal('working').default('working'),
  label_key: z.literal('working').default('working'),
  related_call_ids: z.array(NonBlankStringSchema).default([]),
  source: z.literal('runtime_policy').default('runtime_policy'),
})

export const WebSearchActivitySourceSchema = runtimeObject({
  url: NonBlankStringSchema,
  title: NonBlankStringSchema.nullable().optional().default(null),
  published_at: NonBlankStringSchema.nullable().optional().default(null),
  source: NonBlankStringSchema.nullable().optional().default(null),
})

export const WebSearchActivityDetailsSchema = runtimeObject({
  schema_version: z.literal(2),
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

export const WorkActivityEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('work_activity'),
  item_id: NonBlankStringSchema,
  activity_key: z.enum([
    'preparing',
    'reviewing_context',
    'matching_capabilities',
    'assembling_context',
    'preparing_verification',
    'checking_evidence',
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
  provider_model: NonBlankStringSchema,
  source: z.enum(['provider', 'compaction', 'request_estimate']),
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
  query: NonBlankStringSchema,
  items: z.array(RetrievalItemSchema).default([]),
  duration_ms: z.number().int().min(0).nullable().optional().default(null),
})

export const ToolArtifactRefSchema = runtimeObject({
  reference_id: NonBlankStringSchema,
  summary: TrimmedStringSchema.nullable().optional().default(null),
  reference_kind: z.enum(['json_ref', 'text_ref']).nullable().optional().default(null),
  fetch_tool_name: TrimmedStringSchema.nullable().optional().default(null),
})

const ToolDisplayBaseShape = {
  user_facing_name: NonBlankStringSchema,
  group: NonBlankStringSchema,
  collapse_kind: z.enum(['default', 'search', 'read', 'list', 'skill']).default('default'),
  result_kind: z
    .enum(['text', 'metric', 'table', 'document', 'artifact_ref', 'approval'])
    .default('text'),
  transparent_wrapper: z.boolean().default(false),
  render_grouped: z.boolean().default(false),
  hidden: z.boolean().default(false),
  state: z.enum(['running', 'success', 'error', 'pending', 'ask', 'allow', 'deny', 'passthrough']),
  label: TrimmedStringSchema.nullable().optional().default(null),
  action_label: NonBlankStringSchema.nullish(),
  label_source: z.literal('model').nullish(),
  group_title: runtimeObject({ running: NonBlankStringSchema, completed: NonBlankStringSchema }).nullish(),
  tag: TrimmedStringSchema.nullable().optional().default(null),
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
export const ToolDisplayPayloadSchema = runtimeObject({
  schema_version: z.literal(2),
  ...ToolDisplayBaseShape,
  capability_kind: ToolCapabilityKindSchema,
  interaction_kind: ToolInteractionKindSchema,
  activity_surface: ToolSurfaceSchema,
  result_surface: ToolSurfaceSchema,
})

export const normalizeToolDisplay = (value: unknown): NormalizedToolDisplay | null => {
  const parsed = ToolDisplayPayloadSchema.safeParse(value)
  if (!parsed.success) return null
  const display = parsed.data
  if (display.state === 'running' && display.label_source === 'model' && display.label) {
    return { ...display, action_label: display.action_label ?? display.label }
  }
  if (display.label_source === 'model' && display.state !== 'running') {
    return { ...display, label: null }
  }
  return display
}

export const ToolExecutionGroupSchema = runtimeObject({
  id: NonBlankStringSchema,
  mode: z.enum(['parallel', 'sequential']),
  index: z.number().int().min(0),
  size: z.number().int().min(1),
}).refine((group) => group.index < group.size, {
  message: 'execution group index must be smaller than size',
  path: ['index'],
})

export const ToolCallEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('tool_call'),
  call_id: NonBlankStringSchema,
  tool_name: NonBlankStringSchema,
  item_id: NonBlankStringSchema.nullable().optional().default(null),
  output_index: z.number().int().min(0).nullable().optional().default(null),
  provider_turn: z.number().int().min(0).nullable().optional().default(null),
  arguments: JsonObjectSchema.optional().default({}),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
  execution_group: ToolExecutionGroupSchema.nullable().optional().default(null),
})

export const ToolPermissionRequestEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('tool_permission_request'),
  call_id: NonBlankStringSchema,
  tool_name: NonBlankStringSchema,
  item_id: NonBlankStringSchema.nullable().optional().default(null),
  output_index: z.number().int().min(0).nullable().optional().default(null),
  provider_turn: z.number().int().min(0).nullable().optional().default(null),
  arguments: JsonObjectSchema.optional().default({}),
  reason: TrimmedStringSchema.nullable().optional().default(null),
  matched_rule: TrimmedStringSchema.nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
})

export const ToolPermissionResolvedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('tool_permission_resolved'),
  call_id: NonBlankStringSchema,
  tool_name: NonBlankStringSchema,
  item_id: NonBlankStringSchema.nullable().optional().default(null),
  output_index: z.number().int().min(0).nullable().optional().default(null),
  provider_turn: z.number().int().min(0).nullable().optional().default(null),
  decision: z.enum(['allow', 'ask', 'deny', 'passthrough']),
  answers: z.record(z.string(), PreservedStringSchema).nullable().optional().default(null),
  reason: TrimmedStringSchema.nullable().optional().default(null),
  matched_rule: TrimmedStringSchema.nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
})

export const ToolInvocationOutcomeSchema = runtimeObject({
  schema_version: z.literal(2),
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
  ]),
  execution_state: z.enum(['not_started', 'started', 'completed', 'uncertain']),
  side_effect_state: z.enum(['none', 'possible', 'uncertain']),
  response_action: z.enum([
    'continue',
    'repair_call',
    'discover',
    'continue_without_result',
    'retry_runtime',
    'reconcile',
  ]),
  error_code: TrimmedStringSchema.nullable().optional().default(null),
})

export const ToolResultEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('tool_result'),
  call_id: NonBlankStringSchema,
  tool_name: NonBlankStringSchema,
  item_id: NonBlankStringSchema.nullable().optional().default(null),
  output_index: z.number().int().min(0).nullable().optional().default(null),
  provider_turn: z.number().int().min(0).nullable().optional().default(null),
  status: z.enum(['success', 'error']),
  outcome: ToolInvocationOutcomeSchema,
  summary: TrimmedStringSchema.nullable().optional().default(null),
  output: JsonValueSchema.nullable().optional().default(null),
  artifacts: ArtifactPayloadListSchema.default([]),
  duration_ms: z.number().int().min(0).nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
  execution_group: ToolExecutionGroupSchema.nullable().optional().default(null),
})

export const EvidenceFrontierUpdatedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('evidence_frontier_updated'),
  frontier_version: z.number().int().min(0),
  frontier_size: z.number().int().min(0),
  cause_call_id: NonBlankStringSchema,
  frontier: JsonObjectSchema.optional(),
  // Persisted pre-claim-check events remain readable; new writers omit this field.
  added: z.array(MaterializedToolEvidenceSchema).optional(),
  proof_status: z.enum(['pending', 'available', 'missing']),
  proof_attempts: z.number().int().min(0).default(0),
  proof_error_type: NonBlankStringSchema.nullable().optional().default(null),
})

export const FinancialMissionUpdatedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('financial_mission_updated'),
  mission: runtimeObject({
    mission: JsonObjectSchema,
    nodes: z.array(JsonObjectSchema),
    edges: z.array(JsonObjectSchema),
    resources: z.array(JsonObjectSchema),
  }),
  cause_call_id: NonBlankStringSchema.nullable().optional().default(null),
})

export const VerificationEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('verification'),
  verifier: NonBlankStringSchema.default('guardian'),
  status: z.enum(['passed', 'flagged', 'failed']),
  summary: NonBlankStringSchema,
  graph_hash: TrimmedStringSchema.regex(/^[a-f0-9]{64}$/),
  issues: z.array(AttributionIssueSchema).default([]),
  checked_claim_count: z.number().int().min(0),
  checked_mention_count: z.number().int().min(0),
  checked_formula_count: z.number().int().min(0),
  checked_citation_group_count: z.number().int().min(0).default(0),
})

export const ReasoningWindowStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('reasoning_window_started'),
  window_id: NonBlankStringSchema,
  provider_turn: z.number().int().min(0),
  provider_response_id: NonBlankStringSchema.nullable().optional().default(null),
  requested_effort: NonBlankStringSchema.nullable().optional().default(null),
  effective_effort: NonBlankStringSchema.nullable().optional().default(null),
})

export const ReasoningDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('reasoning_delta'),
  window_id: NonBlankStringSchema,
  provider_turn: z.number().int().min(0),
  provider_response_id: NonBlankStringSchema.nullable().optional().default(null),
  chunk_seq: z.number().int().min(0),
  delta: PreservedStringSchema,
  summary_index: z.number().int().nonnegative().nullable().optional(),
  elapsed_ms: z.number().int().min(0).nullable().optional().default(null),
})

export const ReasoningWindowCompletedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('reasoning_window_completed'),
  window_id: NonBlankStringSchema,
  provider_turn: z.number().int().min(0),
  provider_response_id: NonBlankStringSchema.nullable().optional().default(null),
  duration_ms: z.number().int().min(0),
  reasoning_tokens: z.number().int().min(0).default(0),
  finish_reason: NonBlankStringSchema.nullable().optional().default(null),
  status: z.enum(['completed', 'truncated', 'error', 'cancelled']),
  summary_parts: z.array(z.tuple([z.number().int().nonnegative(), PreservedStringSchema])).optional(),
})

/** One assistant item; null is provisional until the provider resolves its phase. */
export const AssistantMessageStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('assistant_message_started'),
  item_id: NonBlankStringSchema,
  phase: z.enum(['commentary', 'final_answer']).nullable(),
  output_index: z.number().int().min(0),
})

/** Incremental, whitespace-preserving text for one assistant-message item. */
export const AssistantMessageDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('assistant_message_delta'),
  item_id: NonBlankStringSchema,
  phase: z.enum(['commentary', 'final_answer']).nullable(),
  output_index: z.number().int().min(0),
  delta: PreservedStringSchema,
})

/** Native memory source references, carried through live and replayed answers. */
export const MemoryCitationSchema = runtimeObject({
  entries: z.array(
    runtimeObject({
      path: PreservedStringSchema,
      line_start: z.number().int(),
      line_end: z.number().int(),
      note: PreservedStringSchema,
      evidence_id: z.string().optional(),
    })
  ),
  rollout_ids: z.array(PreservedStringSchema),
})

export type MemoryCitation = z.infer<typeof MemoryCitationSchema>

const AssistantMessageEventObjectSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('assistant_message'),
  item_id: NonBlankStringSchema,
  phase: z.enum(['commentary', 'final_answer']).nullable(),
  status: z.enum(['completed', 'retracted']).default('completed'),
  output_index: z.number().int().min(0).default(0),
  text: PreservedStringSchema,
  memory_citation: MemoryCitationSchema.nullable().optional(),
})

const validateAssistantMessagePhase = (
  event: z.infer<typeof AssistantMessageEventObjectSchema>,
  context: z.RefinementCtx
) => {
  if (event.status !== 'retracted' && event.text.trim().length === 0) {
    context.addIssue({
      code: z.ZodIssueCode.custom,
      path: ['text'],
      message: 'Completed assistant messages require non-whitespace text',
    })
  }
  if (event.phase === null && event.status !== 'retracted') {
    context.addIssue({
      code: z.ZodIssueCode.custom,
      path: ['phase'],
      message: 'Completed assistant messages require a resolved phase',
    })
  }
}

export const AssistantMessageEventSchema =
  AssistantMessageEventObjectSchema.superRefine(validateAssistantMessagePhase)

export const FinalResponseIdentitySchema = runtimeObject({
  memory_citation: MemoryCitationSchema.nullable().optional(),
  response_id: NonBlankStringSchema.nullable(),
  item_id: NonBlankStringSchema,
  output_index: z.number().int().min(0),
  provider_turn: z.number().int().min(0),
  phase: z.literal('final_answer'),
})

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
  provider_model: TrimmedStringSchema.nullable().optional().default(null),
  provider_attempts: ProviderAttemptSummarySchema,
})

export const RunFailedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_failed'),
  error: RunErrorSchema,
  usage: TokenUsageSchema.nullable().optional().default(null),
  provider_model: TrimmedStringSchema.nullable().optional().default(null),
  provider_attempts: ProviderAttemptSummarySchema,
})

export const StreamErrorEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('stream_error'),
  error: RunErrorSchema.refine((error) => error.retryable, {
    message: 'Stream errors must be retryable',
    path: ['retryable'],
  }),
  attempt: z.number().int().min(1),
  retry_after_ms: z.number().int().min(0),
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
  AssistantMessageEventObjectSchema,
  AnswerDocumentEventSchema,
  ArtifactEventSchema,
  StreamErrorEventSchema,
  RunCompletedEventSchema,
  RunInterruptedEventSchema,
  RunFailedEventSchema,
]).superRefine((event, context) => {
  if (event.event === 'assistant_message') validateAssistantMessagePhase(event, context)
})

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
export type StreamErrorEvent = z.infer<typeof StreamErrorEventSchema>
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
  /** Server-owned delivery membership, separate from immutable answer provenance. */
  scope?: { threadId: string; turnId: string }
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
  onStreamError?: (payload: StreamErrorEvent) => void
  onRunCompleted?: (payload: RunCompletedEvent) => void
  onRunInterrupted?: (payload: RunInterruptedEvent) => void
  onRunFailed?: (payload: RunFailedEvent) => void
  onEvent?: (event: RuntimeStreamEvent) => void
}
