import { z } from 'zod'

import { AnalysisPartSchema } from './analysisParts'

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

export const EvidenceRecordSchema = z.object({
  record_id: z.string().min(1),
  kind: z.enum(['fact', 'metric', 'finding', 'verification', 'calculation', 'quote']),
  label: z.string().min(1),
  summary: z.string().min(1),
  value: JsonValueSchema.nullable().optional().default(null),
  confidence: z.number().min(0).max(1).nullable().optional().default(null),
  provenance_ids: z.array(z.string()).default([]),
  metadata: JsonObjectSchema.optional().default({}),
})

export const ArtifactPayloadSchema = z.object({
  artifact_id: z.string().min(1),
  kind: z.enum(['table', 'chart', 'json', 'markdown', 'text', 'formula', 'timeseries', 'other']),
  title: z.string().nullable().optional().default(null),
  mime_type: z.string().min(1),
  data: JsonValueSchema,
  provenance_ids: z.array(z.string()).default([]),
  metadata: JsonObjectSchema.optional().default({}),
})

export const RetrievalItemSchema = z.object({
  provenance: ProvenanceRecordSchema,
  score: z.number().min(0).max(1).nullable().optional().default(null),
})

export const VerificationIssueSchema = z.object({
  severity: z.enum(['info', 'warning', 'error']),
  message: z.string().min(1),
  evidence_id: z.string().nullable().optional().default(null),
})

export const VerifiedClaimSchema = z.object({
  fact_id: z.string().min(1),
  label: z.string().min(1),
  source: z.enum(['quant', 'calc', 'scout']),
  display_value: z.string().min(1),
  numeric_value: z.number().nullable().optional().default(null),
  unit: z.string().nullable().optional().default(null),
  match_type: z.enum(['exact', 'fuzzy']),
  confidence: z.number().min(0).max(1),
  tooltip: z.string().min(1),
})

type EvidenceLinkageEnvelope = {
  records: Array<{ record_id: string; provenance_ids: string[] }>
  provenance: Array<{ provenance_id: string }>
  artifacts?: Array<{ artifact_id: string; provenance_ids: string[] }>
  issues?: Array<{ evidence_id: string | null }>
}

const collectEvidenceLinkageIssues = (envelope: EvidenceLinkageEnvelope): z.ZodIssue[] => {
  const issues: z.ZodIssue[] = []
  const seenProvenanceIds = new Set<string>()
  for (const [index, record] of envelope.provenance.entries()) {
    if (seenProvenanceIds.has(record.provenance_id)) {
      issues.push({
        code: z.ZodIssueCode.custom,
        message: `Duplicate provenance_id "${record.provenance_id}"`,
        path: ['provenance', index, 'provenance_id'],
      })
      continue
    }

    seenProvenanceIds.add(record.provenance_id)
  }

  const seenEvidenceIds = new Set<string>()
  for (const [index, record] of envelope.records.entries()) {
    if (seenEvidenceIds.has(record.record_id)) {
      issues.push({
        code: z.ZodIssueCode.custom,
        message: `Duplicate record_id "${record.record_id}"`,
        path: ['records', index, 'record_id'],
      })
    } else {
      seenEvidenceIds.add(record.record_id)
    }

    for (const [provenanceIndex, provenanceId] of record.provenance_ids.entries()) {
      if (!seenProvenanceIds.has(provenanceId)) {
        issues.push({
          code: z.ZodIssueCode.custom,
          message: `Evidence record "${record.record_id}" references unknown provenance "${provenanceId}"`,
          path: ['records', index, 'provenance_ids', provenanceIndex],
        })
      }
    }
  }

  for (const [index, artifact] of (envelope.artifacts ?? []).entries()) {
    for (const [provenanceIndex, provenanceId] of artifact.provenance_ids.entries()) {
      if (!seenProvenanceIds.has(provenanceId)) {
        issues.push({
          code: z.ZodIssueCode.custom,
          message: `Artifact "${artifact.artifact_id}" references unknown provenance "${provenanceId}"`,
          path: ['artifacts', index, 'provenance_ids', provenanceIndex],
        })
      }
    }
  }

  for (const [index, issue] of (envelope.issues ?? []).entries()) {
    if (issue.evidence_id && !seenEvidenceIds.has(issue.evidence_id)) {
      issues.push({
        code: z.ZodIssueCode.custom,
        message: `Verification issue references unknown evidence "${issue.evidence_id}"`,
        path: ['issues', index, 'evidence_id'],
      })
    }
  }

  return issues
}

export const TokenUsageSchema = z.object({
  input_tokens: z.number().default(0),
  output_tokens: z.number().default(0),
  reasoning_tokens: z.number().default(0),
})

export const AnswerPayloadSchema = z.object({
  format: z.enum(['markdown', 'text']).default('markdown'),
  text: NonBlankStringSchema,
  visibility: z.enum(['user', 'transient']).default('user'),
})

export const EvidencePayloadSchema = z.object({
  records: z.array(EvidenceRecordSchema).default([]),
  provenance: z.array(ProvenanceRecordSchema).default([]),
})

export const RunOutputSchema = z.object({
  answer: AnswerPayloadSchema,
  parts: z.array(AnalysisPartSchema).default([]),
  evidence: EvidencePayloadSchema.optional().default({
    records: [],
    provenance: [],
  }),
  artifacts: z.array(ArtifactPayloadSchema).default([]),
  usage: TokenUsageSchema.nullable().optional().default(null),
  duration_ms: z.number().int().min(0).nullable().optional().default(null),
  provider_model: z.string().nullable().optional().default(null),
})

export const RunErrorSchema = z.object({
  code: z.string().nullable().optional().default(null),
  message: z.string().min(1),
  retryable: z.boolean().default(false),
  details: JsonObjectSchema.optional().default({}),
})

export const RunStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_started'),
  graph: z.string().default('vestry'),
  input: NonBlankStringSchema,
  thread_id: z.string().nullable().optional().default(null),
  assistant_id: z.string().nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({}),
})

export const PhaseEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('phase'),
  phase: z.string().min(1),
  status: z.enum(['started', 'completed', 'failed']),
  message: z.string().nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({}),
})

export const WorkUpdateEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('work_update'),
  item_id: z.string().min(1),
  provider_turn: z.number().int().min(0),
  state: z.literal('working').default('working'),
  label_key: z.literal('working').default('working'),
  related_call_ids: z.array(z.string().min(1)).default([]),
  source: z.literal('runtime_policy').default('runtime_policy'),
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

/**
 * Legacy tool displays predate semantic ownership metadata. They remain
 * replayable, but are explicitly versioned so new events cannot silently fall
 * through the compatibility path.
 */
export const ToolDisplayPayloadV1Schema = z
  .object({
    schema_version: z.literal(1).optional().default(1),
    ...ToolDisplayBaseShape,
  })
  .passthrough()

/**
 * Runtime v2 display contract. All semantic and surface fields are mandatory;
 * missing metadata is a contract violation, not an invitation to guess from a
 * tool name or user-facing label.
 */
export const ToolDisplayPayloadV2Schema = z
  .object({
    schema_version: z.literal(2),
    ...ToolDisplayBaseShape,
    capability_kind: ToolCapabilityKindSchema,
    interaction_kind: ToolInteractionKindSchema,
    activity_surface: ToolSurfaceSchema,
    result_surface: ToolSurfaceSchema,
  })
  .passthrough()

export const ToolDisplayPayloadSchema = z.union([
  ToolDisplayPayloadV2Schema,
  ToolDisplayPayloadV1Schema,
])

const LEGACY_ANALYSIS_GROUPS = new Set([
  'cashflow',
  'market',
  'quant',
  'risk',
  'scoring',
  'travel',
  'valuation',
])
const LEGACY_ACTION_GROUPS = new Set([
  'action',
  'automation',
  'memory',
  'onboarding',
  'profile',
  'write',
])

const normalizedLegacyGroup = (group: string): string =>
  group.trim().toLowerCase().replaceAll('-', '_').replaceAll(' ', '_')

const legacyCapabilityKind = (
  display: ToolDisplayPayloadV1
): NormalizedToolDisplay['capability_kind'] => {
  if (display.collapse_kind === 'skill') return 'skill'
  if (display.collapse_kind === 'read' || display.collapse_kind === 'list') return 'read'
  if (display.collapse_kind === 'search') return 'search'

  const group = normalizedLegacyGroup(display.group)
  if (display.result_kind === 'approval') return 'action'
  if (group === 'ledger') return 'read'
  if (group === 'native') return 'command'
  if (group === 'proposal') return 'analysis'
  if (group === 'runtime' && display.result_kind === 'artifact_ref') return 'read'
  if (LEGACY_ANALYSIS_GROUPS.has(group)) return 'analysis'
  if (LEGACY_ACTION_GROUPS.has(group) || group === 'chat') return 'action'
  return 'legacy_unknown'
}

const legacyInteractionKind = (
  display: ToolDisplayPayloadV1
): NormalizedToolDisplay['interaction_kind'] => {
  const group = normalizedLegacyGroup(display.group)
  if (group === 'chat') return 'question'
  if (group === 'proposal' && display.result_kind === 'approval') return 'proposal'
  if (
    display.result_kind === 'approval' ||
    ['pending', 'ask', 'allow', 'deny', 'passthrough'].includes(display.state)
  ) {
    return 'permission'
  }
  return 'none'
}

/**
 * The only legacy compatibility boundary for tool display payloads. V1 data is
 * upgraded once from stable legacy fields; renderers consume this normalized
 * result and never infer semantics from names or labels.
 */
export const normalizeToolDisplay = (value: unknown): NormalizedToolDisplay | null => {
  const parsed = ToolDisplayPayloadSchema.safeParse(value)
  if (!parsed.success) return null
  const display = parsed.data
  if (display.schema_version === 2) return display

  const interactionKind = legacyInteractionKind(display)
  return {
    ...display,
    capability_kind: legacyCapabilityKind(display),
    interaction_kind: interactionKind,
    activity_surface: 'work',
    result_surface:
      interactionKind !== 'none'
        ? 'interaction'
        : display.result_kind === 'artifact_ref' || display.artifact_ref !== null
          ? 'answer_body'
          : 'work',
  }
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
  provenance: z.array(ProvenanceRecordSchema).default([]),
  evidence: z.array(EvidenceRecordSchema).default([]),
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
  provenance: z.array(ProvenanceRecordSchema).default([]),
  claims: z.array(VerifiedClaimSchema).default([]),
  issues: z.array(VerificationIssueSchema).default([]),
  evidence: z.array(EvidenceRecordSchema).default([]),
})

export const ReasoningDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('reasoning_delta'),
  delta: z.string(),
  elapsed_ms: z.number().int().min(0).optional(),
})

export const ReasoningEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('reasoning'),
  reasoning_tokens: z.number().int().min(0),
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

export const AnswerDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('answer_delta'),
  format: z.enum(['markdown', 'text']).default('markdown'),
  delta: z.string(),
  visibility: z.enum(['user', 'transient']).default('user'),
})

export const ArtifactEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('artifact'),
  provenance: z.array(ProvenanceRecordSchema).default([]),
  artifact: ArtifactPayloadSchema,
})

export const RunCompletedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_completed'),
  output: RunOutputSchema,
})

export const RunFailedEventSchema = RuntimeEventBaseSchema.extend({
  event: z.literal('run_failed'),
  error: RunErrorSchema,
})

export const RuntimeStreamEventSchema = z.discriminatedUnion('event', [
  RunStartedEventSchema,
  PhaseEventSchema,
  WorkUpdateEventSchema,
  RetrievalEventSchema,
  ToolCallEventSchema,
  ToolPermissionRequestEventSchema,
  ToolPermissionResolvedEventSchema,
  ToolResultEventSchema,
  VerificationEventSchema,
  ReasoningDeltaEventSchema,
  ReasoningEventSchema,
  AssistantMessageStartedEventSchema,
  AssistantMessageDeltaEventSchema,
  AssistantMessageEventSchema,
  AnswerDeltaEventSchema,
  ArtifactEventSchema,
  RunCompletedEventSchema,
  RunFailedEventSchema,
])

const validateRuntimeEventLinkage = (event: RuntimeStreamEvent): RuntimeStreamEvent => {
  let issues: z.ZodIssue[] = []

  switch (event.event) {
    case 'tool_result':
      issues = collectEvidenceLinkageIssues({
        records: event.evidence,
        provenance: event.provenance,
        artifacts: event.artifacts,
      })
      break
    case 'verification':
      issues = collectEvidenceLinkageIssues({
        records: event.evidence,
        provenance: event.provenance,
        issues: event.issues,
      })
      break
    case 'artifact':
      issues = collectEvidenceLinkageIssues({
        records: [],
        provenance: event.provenance,
        artifacts: [event.artifact],
      })
      break
    case 'run_completed':
      issues = collectEvidenceLinkageIssues({
        records: event.output.evidence.records,
        provenance: event.output.evidence.provenance,
        artifacts: event.output.artifacts,
      })
      break
    default:
      break
  }

  if (issues.length > 0) {
    throw new z.ZodError(issues)
  }

  return event
}

export type RunStartedEvent = z.infer<typeof RunStartedEventSchema>
export type PhaseEvent = z.infer<typeof PhaseEventSchema>
export type WorkUpdateEvent = z.infer<typeof WorkUpdateEventSchema>
export type RetrievalEvent = z.infer<typeof RetrievalEventSchema>
export type ToolCallEvent = z.infer<typeof ToolCallEventSchema>
export type ToolPermissionRequestEvent = z.infer<typeof ToolPermissionRequestEventSchema>
export type ToolPermissionResolvedEvent = z.infer<typeof ToolPermissionResolvedEventSchema>
export type ToolResultEvent = z.infer<typeof ToolResultEventSchema>
export type VerificationEvent = z.infer<typeof VerificationEventSchema>
export type ReasoningDeltaEvent = z.infer<typeof ReasoningDeltaEventSchema>
export type ReasoningEvent = z.infer<typeof ReasoningEventSchema>
export type AssistantMessageStartedEvent = z.infer<typeof AssistantMessageStartedEventSchema>
export type AssistantMessageDeltaEvent = z.infer<typeof AssistantMessageDeltaEventSchema>
export type AssistantMessageEvent = z.infer<typeof AssistantMessageEventSchema>
export type AnswerDeltaEvent = z.infer<typeof AnswerDeltaEventSchema>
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
export type EvidenceRecord = z.infer<typeof EvidenceRecordSchema>
export type ArtifactPayload = z.infer<typeof ArtifactPayloadSchema>
export type ToolDisplayPayloadV1 = z.infer<typeof ToolDisplayPayloadV1Schema>
export type ToolDisplayPayloadV2 = z.infer<typeof ToolDisplayPayloadV2Schema>
export type ToolDisplayPayload = z.infer<typeof ToolDisplayPayloadSchema>
export type ToolCapabilityKind = z.infer<typeof ToolCapabilityKindSchema>
export type ToolInteractionKind = z.infer<typeof ToolInteractionKindSchema>
export type ToolSurface = z.infer<typeof ToolSurfaceSchema>
export type NormalizedToolDisplay = ToolDisplayPayload & {
  capability_kind: ToolCapabilityKind | 'legacy_unknown'
  interaction_kind: ToolInteractionKind
  activity_surface: ToolSurface
  result_surface: ToolSurface
}
export type ToolExecutionGroup = z.infer<typeof ToolExecutionGroupSchema>
export type RetrievalItem = z.infer<typeof RetrievalItemSchema>
export type VerificationIssue = z.infer<typeof VerificationIssueSchema>
export type TokenUsage = z.infer<typeof TokenUsageSchema>
export type AnswerPayload = z.infer<typeof AnswerPayloadSchema>
export type EvidencePayload = z.infer<typeof EvidencePayloadSchema>
export type RunOutput = z.infer<typeof RunOutputSchema>
export type RunError = z.infer<typeof RunErrorSchema>

export interface SseParserOptions {
  onRunStarted?: (payload: RunStartedEvent) => void
  onPhase?: (payload: PhaseEvent) => void
  onWorkUpdate?: (payload: WorkUpdateEvent) => void
  onRetrieval?: (payload: RetrievalEvent) => void
  onToolCall?: (payload: ToolCallEvent) => void
  onToolPermissionRequest?: (payload: ToolPermissionRequestEvent) => void
  onToolPermissionResolved?: (payload: ToolPermissionResolvedEvent) => void
  onToolResult?: (payload: ToolResultEvent) => void
  onVerification?: (payload: VerificationEvent) => void
  /** Incremental reasoning text delta from LangGraph raw reasoning rollout */
  onReasoningDelta?: (payload: ReasoningDeltaEvent) => void
  /** Reasoning summary event carrying total token count (no delta text) */
  onReasoning?: (payload: ReasoningEvent) => void
  onAssistantMessageStarted?: (payload: AssistantMessageStartedEvent) => void
  onAssistantMessageDelta?: (payload: AssistantMessageDeltaEvent) => void
  onAssistantMessage?: (payload: AssistantMessageEvent) => void
  onAnswerDelta?: (payload: AnswerDeltaEvent) => void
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
  const parsedEvent = validateRuntimeEventLinkage(RuntimeStreamEventSchema.parse(payload))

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
    case 'phase':
      options.onPhase?.(parsedEvent)
      break
    case 'work_update':
      options.onWorkUpdate?.(parsedEvent)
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
    case 'reasoning_delta':
      options.onReasoningDelta?.(parsedEvent)
      break
    case 'reasoning':
      options.onReasoning?.(parsedEvent)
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
    case 'answer_delta':
      options.onAnswerDelta?.(parsedEvent)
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
