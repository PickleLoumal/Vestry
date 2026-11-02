import { sha256 } from '@noble/hashes/sha256'
import { bytesToHex } from '@noble/hashes/utils'
import { z } from 'zod'
import { canonicalJsonString } from './canonicalJson'
import type { components } from './openapi'

type GeneratedCanonicalLiteral = components['schemas']['CanonicalLiteral']
type GeneratedCanonicalQuantity = components['schemas']['CanonicalQuantity']
type GeneratedEvidenceItem = components['schemas']['EvidenceItem']
type GeneratedLiteralSemanticKey = components['schemas']['LiteralSemanticKey']
type GeneratedQuantityPresentationTransform = components['schemas']['QuantityPresentationTransform']
type GeneratedQuantitySemanticKey = components['schemas']['QuantitySemanticKey']

const Id = z.string().trim().min(1)
// Evidence values are source data, not identifiers. Match the Python contract:
// empty strings and whitespace are meaningful and must survive live/replay.
const SourceText = z.string()
const Hash = z.string().regex(/^[a-f0-9]{64}$/)
const NullableId = Id.nullable()
const OptionalNullableId = NullableId.optional().default(null)
const OptionalNullableString = z.string().nullable().optional().default(null)
const Confidence = z.number().min(0).max(1)
const DecimalString = z.string().regex(/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/)

const sha256Hex = (value: string): string => bytesToHex(sha256(new TextEncoder().encode(value)))

const JsonValueSchema: z.ZodType<unknown> = z.lazy(() =>
  z.union([
    z.string(),
    z.number().finite(),
    z.boolean(),
    z.null(),
    z.array(JsonValueSchema),
    z.record(z.string(), JsonValueSchema),
  ])
)

export const TextMarkSchema = z.enum(['strong', 'emphasis', 'code', 'strikethrough'])

const QuantitySemanticKeyShape = {
  metric_id: Id,
  entity_id: OptionalNullableId,
  period_id: OptionalNullableId,
  aggregation: OptionalNullableId,
  scenario_id: OptionalNullableId,
  canonical_unit: Id,
} satisfies Record<keyof GeneratedQuantitySemanticKey, z.ZodTypeAny>

export const QuantitySemanticKeySchema = z.object(QuantitySemanticKeyShape).strict()

const QuantityPresentationTransformShape = {
  transform_id: Id,
  operation: z.enum(['identity', 'quantize']),
  display_decimal: DecimalString,
  canonical_unit: Id,
  quantum: DecimalString,
  rounding_mode: z.enum(['ROUND_HALF_EVEN', 'ROUND_HALF_UP', 'ROUND_DOWN']),
  notation_scale: DecimalString,
} satisfies Record<keyof GeneratedQuantityPresentationTransform, z.ZodTypeAny>

export const QuantityPresentationTransformSchema = z
  .object(QuantityPresentationTransformShape)
  .strict()

const LiteralSemanticKeyShape = {
  field_id: Id,
  entity_id: Id,
  period_id: OptionalNullableId,
  scenario_id: OptionalNullableId,
} satisfies Record<keyof GeneratedLiteralSemanticKey, z.ZodTypeAny>

export const LiteralSemanticKeySchema = z.object(LiteralSemanticKeyShape).strict()

const CanonicalLiteralShape = {
  lexical_value: SourceText,
  datatype: z.enum(['string', 'date', 'datetime', 'boolean', 'identifier', 'null']),
  semantic_key: LiteralSemanticKeySchema,
} satisfies Record<keyof GeneratedCanonicalLiteral, z.ZodTypeAny>

export const CanonicalLiteralSchema = z
  .object(CanonicalLiteralShape)
  .strict()
  .superRefine((literal, ctx) => {
    if (
      (literal.datatype === 'date' || literal.datatype === 'datetime') &&
      literal.lexical_value.trim().length === 0
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['lexical_value'],
        message: 'Calendar literals require a value',
      })
    }
    if (
      literal.datatype === 'boolean' &&
      literal.lexical_value !== 'true' &&
      literal.lexical_value !== 'false'
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['lexical_value'],
        message: "Boolean literals must be 'true' or 'false'",
      })
    }
    if (literal.datatype === 'null' && literal.lexical_value !== 'null') {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['lexical_value'],
        message: "Null literals must use the JSON lexical value 'null'",
      })
    }
  })

const CanonicalQuantityShape = {
  decimal_value: DecimalString,
  dimension: z.enum([
    'currency',
    'duration',
    'percentage',
    'ratio',
    'rate',
    'count',
    'scalar',
    'shares',
  ]),
  canonical_unit: Id,
  currency: z
    .string()
    .length(3)
    .regex(/^[A-Z]{3}$/)
    .nullable()
    .optional()
    .default(null),
  per_unit: OptionalNullableId,
  measure: OptionalNullableId,
  entity_scope: OptionalNullableId,
  temporal_scope: OptionalNullableId,
  aggregation: OptionalNullableId,
  scenario_id: OptionalNullableId,
  semantic_key: QuantitySemanticKeySchema.nullable().optional().default(null),
  semantic_role: z
    .enum([
      'observation',
      'goal_threshold',
      'policy_threshold',
      'formula_constant',
      'conversion_factor',
    ])
    .optional()
    .default('observation'),
} satisfies Record<keyof GeneratedCanonicalQuantity, z.ZodTypeAny>

export const CanonicalQuantitySchema = z
  .object(CanonicalQuantityShape)
  .strict()
  .superRefine((quantity, ctx) => {
    if (quantity.dimension === 'currency' && quantity.currency === null) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['currency'],
        message: 'Currency quantities require an ISO currency code',
      })
    }
    if (quantity.dimension !== 'currency' && quantity.currency !== null) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['currency'],
        message: 'currency is only valid for currency quantities',
      })
    }
  })

export const SourceRecordSchema = z
  .object({
    source_id: Id,
    source_kind: z.enum(['quant', 'calc', 'market', 'ledger', 'web', 'user', 'document']),
    title: Id,
    source_revision: Id,
    captured_at: OptionalNullableString,
    uri: OptionalNullableString,
    content_hash: Hash,
    metadata: z.record(z.string(), JsonValueSchema),
  })
  .strict()

const EvidenceItemShape = {
  evidence_id: Id,
  origin_run_id: Id,
  origin_call_id: Id,
  tool_name: Id,
  source: z.enum(['quant', 'calc', 'market', 'ledger', 'web', 'user', 'document']),
  kind: z.enum(['fact', 'quote', 'observation', 'calculation']),
  label: Id,
  display_value: SourceText,
  presentation: z
    .object({ value: SourceText, amounts: z.record(z.string(), z.string()) })
    .strict()
    .nullable()
    .optional(),
  quantity: CanonicalQuantitySchema.nullable().optional().default(null),
  literal: CanonicalLiteralSchema.nullable().optional().default(null),
  structured: z.record(z.string(), z.unknown()).nullable().optional(),
  source_revision: Id,
  locator: Id,
  captured_at: OptionalNullableString,
  confidence: Confidence.nullable().optional().default(null),
  source_authority: z
    .enum([
      'current_run_live',
      'current_run_derivation',
      'user_current_turn',
      'historical_profile',
      'parametric_unattributed',
    ])
    .nullable()
    .optional()
    .default(null),
  presentations: z.array(QuantityPresentationTransformSchema).optional().default([]),
  source_span_ids: z.array(Id).min(1),
  metadata: z.record(z.string(), JsonValueSchema),
} satisfies Record<keyof GeneratedEvidenceItem, z.ZodTypeAny>

export const EVIDENCE_WIRE_KEYS_BY_SCHEMA = Object.freeze({
  CanonicalLiteral: Object.freeze(Object.keys(CanonicalLiteralShape).sort()),
  CanonicalQuantity: Object.freeze(Object.keys(CanonicalQuantityShape).sort()),
  EvidenceItem: Object.freeze(Object.keys(EvidenceItemShape).sort()),
  LiteralSemanticKey: Object.freeze(Object.keys(LiteralSemanticKeyShape).sort()),
  QuantityPresentationTransform: Object.freeze(
    Object.keys(QuantityPresentationTransformShape).sort()
  ),
  QuantitySemanticKey: Object.freeze(Object.keys(QuantitySemanticKeyShape).sort()),
})

export const EvidenceItemSchema = z
  .object(EvidenceItemShape)
  .strict()
  .superRefine((evidence, ctx) => {
    if (evidence.quantity !== null && evidence.literal !== null) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['literal'],
        message: 'Evidence cannot contain both a quantity and a literal',
      })
    }
    if (evidence.literal !== null && evidence.display_value !== evidence.literal.lexical_value) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['display_value'],
        message: 'Literal evidence display_value must equal its canonical lexical_value',
      })
    }
  })

export const EvidenceHandleSchema = z
  .object({
    alias: z.string().regex(/^e_[a-f0-9]{20}$/),
    evidence_id: Id,
    display_value: SourceText,
  })
  .strict()

/**
 * Current-run evidence reference carried by a completed tool result. The
 * opaque `vN` token is only a stream-local authoring reference; `item` remains
 * the canonical evidence identity and is promoted into the final graph later.
 */
export const MaterializedToolEvidenceSchema = z
  .object({
    model_ref: z.string().regex(/^v[1-9][0-9]*$/),
    locator: OptionalNullableId,
    handle: EvidenceHandleSchema,
    item: EvidenceItemSchema,
  })
  .strict()

export type MaterializedToolEvidence = z.infer<typeof MaterializedToolEvidenceSchema>

export const materializedEvidenceFromToolOutput = (output: unknown): MaterializedToolEvidence[] => {
  if (!output || typeof output !== 'object' || Array.isArray(output)) return []
  const evidence = (output as Record<string, unknown>).evidence
  if (!Array.isArray(evidence)) return []
  return evidence.flatMap((candidate) => {
    const parsed = MaterializedToolEvidenceSchema.safeParse(candidate)
    return parsed.success ? [parsed.data] : []
  })
}

export const TextEvidenceSpanSchema = z
  .object({
    kind: z.literal('text'),
    span_id: Id,
    source_id: Id,
    source_revision: Id,
    start_byte: z.number().int().nonnegative(),
    end_byte: z.number().int().nonnegative(),
    quote: Id,
    quote_hash: Hash.optional(),
  })
  .strict()
  .refine((span) => span.end_byte >= span.start_byte, {
    message: 'Text evidence span ends before it starts',
    path: ['end_byte'],
  })

export const StructuredEvidenceSpanSchema = z
  .object({
    kind: z.literal('structured'),
    span_id: Id,
    source_id: Id,
    source_revision: Id,
    locator: Id,
    record_key: OptionalNullableString,
  })
  .strict()

export const EvidenceSpanSchema = z.union([TextEvidenceSpanSchema, StructuredEvidenceSpanSchema])

const InlineBase = { node_id: Id }
const MarkedInlineBase = { ...InlineBase, marks: z.array(TextMarkSchema) }

export const TextInlineSchema = z
  .object({ type: z.literal('text'), ...MarkedInlineBase, text: z.string() })
  .strict()
export const LinkInlineSchema = z
  .object({
    type: z.literal('link'),
    ...MarkedInlineBase,
    href: Id,
    text: z.string(),
    title: OptionalNullableString,
  })
  .strict()
export const InlineMathSchema = z
  .object({ type: z.literal('inline_math'), ...InlineBase, value: z.string() })
  .strict()
export const SoftBreakInlineSchema = z
  .object({ type: z.literal('soft_break'), ...InlineBase })
  .strict()
export const HardBreakInlineSchema = z
  .object({ type: z.literal('hard_break'), ...InlineBase })
  .strict()
export const EvidenceValueInlineSchema = z
  .object({
    type: z.literal('evidence_value'),
    ...MarkedInlineBase,
    mention_id: Id,
    evidence_id: Id,
    claim_id: Id,
    edge_id: Id,
    display_value: z.string().nullable().optional(),
  })
  .strict()
export const TerminalCitationInlineSchema = z
  .object({
    type: z.literal('terminal_citation'),
    ...InlineBase,
    citation_group_id: Id,
  })
  .strict()

export const InlineNodeSchema = z.discriminatedUnion('type', [
  TextInlineSchema,
  LinkInlineSchema,
  InlineMathSchema,
  SoftBreakInlineSchema,
  HardBreakInlineSchema,
  EvidenceValueInlineSchema,
  TerminalCitationInlineSchema,
])

export type InlineNode = z.infer<typeof InlineNodeSchema>

export const TableCellSchema = z
  .object({
    cell_id: Id,
    inlines: z.array(InlineNodeSchema),
    alignment: z.enum(['left', 'center', 'right']).nullable().optional(),
  })
  .strict()

export type AnswerBlock =
  | { type: 'paragraph'; block_id: string; inlines: InlineNode[] }
  | { type: 'heading'; block_id: string; level: number; inlines: InlineNode[] }
  | { type: 'code_block'; block_id: string; value: string; language: string | null }
  | { type: 'math_block'; block_id: string; value: string }
  | { type: 'thematic_break'; block_id: string }
  | { type: 'notice'; block_id: string; tone: 'info' | 'warning' | 'error'; inlines: InlineNode[] }
  | { type: 'artifact_ref'; block_id: string; artifact_id: string }
  | { type: 'proposal_ref'; block_id: string; group_id: string }
  | {
      type: 'table'
      block_id: string
      header: z.infer<typeof TableCellSchema>[]
      rows: z.infer<typeof TableCellSchema>[][]
      result_evidence_id?: string
      result_columns?: string[]
    }
  | {
      type: 'list'
      block_id: string
      ordered: boolean
      start: number | null
      items: Array<{ item_id: string; blocks: AnswerBlock[]; checked?: boolean | null }>
    }
  | { type: 'blockquote'; block_id: string; blocks: AnswerBlock[] }

export const AnswerBlockSchema: z.ZodType<AnswerBlock, unknown> = z.lazy(() =>
  z.discriminatedUnion('type', [
    z
      .object({ type: z.literal('paragraph'), block_id: Id, inlines: z.array(InlineNodeSchema) })
      .strict(),
    z
      .object({
        type: z.literal('heading'),
        block_id: Id,
        level: z.number().int().min(1).max(6),
        inlines: z.array(InlineNodeSchema),
      })
      .strict(),
    z
      .object({
        type: z.literal('code_block'),
        block_id: Id,
        value: z.string(),
        language: OptionalNullableString,
      })
      .strict(),
    z.object({ type: z.literal('math_block'), block_id: Id, value: z.string() }).strict(),
    z.object({ type: z.literal('thematic_break'), block_id: Id }).strict(),
    z
      .object({
        type: z.literal('notice'),
        block_id: Id,
        tone: z.enum(['info', 'warning', 'error']),
        inlines: z.array(InlineNodeSchema),
      })
      .strict(),
    z.object({ type: z.literal('artifact_ref'), block_id: Id, artifact_id: Id }).strict(),
    z.object({ type: z.literal('proposal_ref'), block_id: Id, group_id: Id }).strict(),
    z
      .object({
        type: z.literal('table'),
        block_id: Id,
        header: z.array(TableCellSchema),
        rows: z.array(z.array(TableCellSchema)),
        result_evidence_id: Id.optional(),
        result_columns: z.array(Id).optional(),
      })
      .strict(),
    z
      .object({
        type: z.literal('list'),
        block_id: Id,
        ordered: z.boolean(),
        start: z.number().int().min(1).nullable().optional().default(null),
        items: z.array(
          z
            .object({
              item_id: Id,
              blocks: z.array(AnswerBlockSchema),
              checked: z.boolean().nullable().optional(),
            })
            .strict()
        ),
      })
      .strict(),
    z
      .object({ type: z.literal('blockquote'), block_id: Id, blocks: z.array(AnswerBlockSchema) })
      .strict(),
  ])
)

export const AnswerDocumentSchema = z
  .object({
    schema_version: z.literal(2),
    document_id: Id,
    revision: z.number().int().min(1),
    visibility: z.enum(['user', 'transient']),
    blocks: z.array(AnswerBlockSchema),
    plain_text: z.string(),
    suggested_actions: z.array(z.object({
      kind: z.enum(['task', 'question']),
      label: z.string().min(1).max(240),
      prompt: z.string().min(1).max(4000),
    }).strict()).max(8).optional(),
    digest: Hash,
  })
  .strict()

export const DocPointSchema = z
  .object({
    block_id: Id,
    container_id: Id,
    leaf_id: Id,
    utf8_offset: z.number().int().nonnegative(),
    affinity: z.enum(['before', 'after']),
  })
  .strict()

export const AnswerSpanSchema = z
  .object({
    span_id: Id,
    claim_id: Id,
    start: DocPointSchema,
    end: DocPointSchema,
    quote: Id,
    quote_hash: Hash.optional(),
  })
  .strict()
  .refine((span) => span.start.block_id === span.end.block_id, {
    message: 'Answer span must remain within one block',
    path: ['end', 'block_id'],
  })
  .refine((span) => span.start.container_id === span.end.container_id, {
    message: 'Answer span must remain within one inline container',
    path: ['end', 'container_id'],
  })

export const SentenceSpanSchema = z
  .object({
    span_id: Id,
    citation_group_id: Id,
    start: DocPointSchema,
    end: DocPointSchema,
    quote: Id,
    quote_hash: Hash.optional(),
  })
  .strict()

export const SentenceCitationGroupSchema = z
  .object({
    citation_group_id: Id,
    ordinal: z.number().int().nonnegative(),
    sentence_span_id: Id,
    claim_ids: z.array(Id).min(1),
    edge_ids: z.array(Id).min(1),
  })
  .strict()

export const AtomicClaimSchema = z
  .object({
    claim_id: Id,
    ordinal: z.number().int().nonnegative(),
    claim_text: Id,
    answer_span_id: Id,
    claim_type: z.enum(['numeric', 'qualitative', 'comparative', 'derived', 'recommendation']),
    verifiability: z.enum(['verifiable', 'interpretive', 'normative']),
    entity_scope: OptionalNullableId,
    temporal_scope: OptionalNullableId,
    polarity: z.enum(['positive', 'negative']),
  })
  .strict()

export const EvidenceBindingSchema = z
  .object({
    evidence_id: Id,
    value_mention_ids: z.array(Id),
    evidence_span_ids: z.array(Id),
    role: z.enum(['premise', 'context', 'counterevidence']),
    necessity: z.enum(['necessary', 'redundant', 'unknown']),
  })
  .strict()

export const ClaimEvidenceEdgeSchema = z
  .object({
    edge_id: Id,
    claim_id: Id,
    relation: z.enum(['supports', 'contradicts', 'insufficient']),
    support_mode: z.enum(['direct', 'derived', 'joint']),
    bindings: z.array(EvidenceBindingSchema),
    formula_id: OptionalNullableId,
    confidence: Confidence,
    evaluator: Id,
    explanation: OptionalNullableString,
  })
  .strict()
  .superRefine((edge, ctx) => {
    if (edge.relation !== 'insufficient' && edge.bindings.length === 0) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['bindings'],
        message: 'Evidence is required',
      })
    }
    if (edge.support_mode === 'joint' && edge.bindings.length < 2) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['bindings'],
        message: 'Joint support needs two bindings',
      })
    }
    if ((edge.support_mode === 'derived') !== (edge.formula_id !== null)) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['formula_id'],
        message: 'Derived support requires exactly one formula',
      })
    }
  })

export const ClaimAssessmentSchema = z
  .object({
    assessment_id: Id,
    claim_id: Id,
    status: z.enum([
      'verified_direct',
      'verified_derived',
      'supported_external',
      'user_supplied',
      'unsupported',
      'contradicted',
      'unverifiable',
      'interpretive',
    ]),
    edge_ids: z.array(Id),
    confidence: Confidence,
    reason_codes: z.array(Id),
    authoritative: z.boolean(),
  })
  .strict()

const FormulaBaseShape = {
  formula_id: Id,
  output_evidence_id: Id,
  input_evidence_ids: z.array(Id),
}

export const DecimalExpressionFormulaRecordSchema = z
  .object({
    ...FormulaBaseShape,
    kind: z.literal('decimal_expression'),
    input_evidence_ids: z.array(Id).min(1),
    expression: Id,
    evaluator_version: z.literal('decimal-expression-v1'),
    precision: z.number().int().min(1),
    rounding_mode: Id,
  })
  .strict()

export const DateBucketFormulaRecordSchema = z
  .object({
    ...FormulaBaseShape,
    kind: z.literal('date_bucket'),
    input_evidence_ids: z.tuple([Id]),
    unit: z.enum(['year', 'quarter', 'month', 'week', 'day']),
    timezone: z.string().optional(),
    evaluator_version: z.literal('arrow-calendar-v1'),
  })
  .strict()

export const FormulaRecordSchema = z.discriminatedUnion('kind', [
  DecimalExpressionFormulaRecordSchema,
  DateBucketFormulaRecordSchema,
  z.object({
    ...FormulaBaseShape,
    kind: z.literal('period_equivalent'),
    input_evidence_ids: z.tuple([Id]),
    per_unit: z.enum(['year', 'quarter', 'month', 'week', 'day']),
  }).strict(),
  z.object({
    ...FormulaBaseShape,
    kind: z.literal('domain_function'),
    input_evidence_ids: z.tuple([Id]),
    output_path: Id,
  }).strict(),
  z.object({
    ...FormulaBaseShape,
    kind: z.literal('literal_extremum'),
    input_evidence_ids: z.array(Id).min(1),
    operation: z.enum(['min', 'max']),
    evaluator_version: z.literal('arrow-extremum-v1'),
  }).strict(),
])

export const AttributionIssueSchema = z
  .object({
    code: Id,
    severity: z.enum(['info', 'warning', 'error']),
    message: Id,
    claim_id: OptionalNullableId,
    evidence_id: OptionalNullableId,
    mention_id: OptionalNullableId,
    span_id: OptionalNullableId,
  })
  .strict()

export const AttributionMetricSchema = z
  .object({
    name: Id,
    numerator: z.number().int().nonnegative(),
    denominator: z.number().int().nonnegative(),
    value: DecimalString,
  })
  .strict()

export const AttributionGraphSnapshotSchema = z
  .object({
    schema_version: z.literal(4),
    graph_id: Id,
    run_id: Id,
    session_id: Id,
    document_id: Id,
    revision: z.number().int().min(1),
    sources: z.array(SourceRecordSchema),
    evidence: z.array(EvidenceItemSchema),
    evidence_spans: z.array(EvidenceSpanSchema),
    claims: z.array(AtomicClaimSchema),
    answer_spans: z.array(AnswerSpanSchema),
    sentence_spans: z.array(SentenceSpanSchema),
    citation_groups: z.array(SentenceCitationGroupSchema),
    edges: z.array(ClaimEvidenceEdgeSchema),
    assessments: z.array(ClaimAssessmentSchema),
    formulas: z.array(FormulaRecordSchema),
    issues: z.array(AttributionIssueSchema),
    metrics: z.array(AttributionMetricSchema),
    graph_hash: Hash,
  })
  .strict()

export type CanonicalQuantity = z.infer<typeof CanonicalQuantitySchema>
export type QuantitySemanticKey = z.infer<typeof QuantitySemanticKeySchema>
export type QuantityPresentationTransform = z.infer<typeof QuantityPresentationTransformSchema>
export type LiteralSemanticKey = z.infer<typeof LiteralSemanticKeySchema>
export type CanonicalLiteral = z.infer<typeof CanonicalLiteralSchema>
export type SourceRecord = z.infer<typeof SourceRecordSchema>
export type EvidenceItem = z.infer<typeof EvidenceItemSchema>

/** Read server-authored presentation; never parse, round or convert money here. */
export const evidenceDisplayValue = (item: EvidenceItem | undefined): string =>
  item?.presentation?.value ?? item?.display_value ?? ''

export const evidenceAmountDisplay = (item: EvidenceItem, key: string): string | null =>
  item.presentation?.amounts[key] ?? null
export type EvidenceSpan = z.infer<typeof EvidenceSpanSchema>
export type AnswerDocument = z.infer<typeof AnswerDocumentSchema>
export type AtomicClaim = z.infer<typeof AtomicClaimSchema>
export type SentenceCitationGroup = z.infer<typeof SentenceCitationGroupSchema>
export type ClaimEvidenceEdge = z.infer<typeof ClaimEvidenceEdgeSchema>
export type ClaimAssessment = z.infer<typeof ClaimAssessmentSchema>
export type FormulaRecord = z.infer<typeof FormulaRecordSchema>
export type AttributionGraphSnapshot = z.infer<typeof AttributionGraphSnapshotSchema>
export type AttributedAnswer = {
  document: AnswerDocument
  attribution: AttributionGraphSnapshot
}

export const AttributedAnswerSchema: z.ZodType<AttributedAnswer, unknown> = z
  .object({ document: AnswerDocumentSchema, attribution: AttributionGraphSnapshotSchema })
  .strict()
  .superRefine((answer, ctx) => validateClosure(answer, ctx))

export class ProtocolViolation extends Error {
  readonly issues: z.ZodIssue[]

  constructor(message: string, issues: z.ZodIssue[] = []) {
    super(message)
    this.name = 'ProtocolViolation'
    this.issues = issues
  }
}

export const parseAttributedAnswer = (value: unknown): AttributedAnswer => {
  const parsed = AttributedAnswerSchema.safeParse(value)
  if (!parsed.success) {
    throw new ProtocolViolation('Invalid attributed answer contract', parsed.error.issues)
  }
  return parsed.data
}

/** Copy the same server-formatted values as the renderer, keeping proof text intact. */
export const attributedAnswerDisplayText = (answer: AttributedAnswer): string => {
  const evidence = new Map(answer.attribution.evidence.map((item) => [item.evidence_id, item]))
  const inlines = (nodes: InlineNode[]): string =>
    nodes
      .map((node) =>
        node.type === 'evidence_value'
          ? node.display_value ?? evidenceDisplayValue(evidence.get(node.evidence_id))
          : inlineText(node, evidence)
      )
      .join('')
  const blocks = (items: AnswerBlock[]): string =>
    items
      .map((block): string => {
        if (block.type === 'paragraph' || block.type === 'heading' || block.type === 'notice')
          return inlines(block.inlines)
        if (block.type === 'table')
          return [block.header, ...block.rows]
            .map((row) => row.map((cell) => inlines(cell.inlines)).join('\t'))
            .join('\n')
        if (block.type === 'list') return block.items.map((item) => blocks(item.blocks)).join('\n')
        if (block.type === 'blockquote') return blocks(block.blocks)
        if (block.type === 'code_block' || block.type === 'math_block') return block.value
        return ''
      })
      .filter(Boolean)
      .join('\n\n')
  return blocks(answer.document.blocks) || answer.document.plain_text
}

/** Project only bound value leaves; raw quotations and proof offsets stay unchanged. */
export const attributedAnswerDisplaySpans = (
  answer: AttributedAnswer,
  evidenceIndex?: ReadonlyMap<string, EvidenceItem>
): Map<string, string> => {
  const evidence =
    evidenceIndex ?? new Map(answer.attribution.evidence.map((item) => [item.evidence_id, item]))
  const containers = new Map<string, InlineNode[]>()
  walkBlocks(answer.document.blocks, (block) => {
    for (const container of blockInlineContainers(block))
      containers.set(container.containerId, container.inlines)
  })
  const spans = [...answer.attribution.answer_spans, ...answer.attribution.sentence_spans]
  return new Map(
    spans.map((span) => {
      const leaves = containers.get(span.start.container_id) ?? []
      const first = leaves.findIndex((leaf) => leaf.node_id === span.start.leaf_id)
      const last = leaves.findIndex((leaf) => leaf.node_id === span.end.leaf_id)
      if (first < 0 || last < first)
        throw new ProtocolViolation(`Invalid display span ${span.span_id}`)
      const text = leaves
        .slice(first, last + 1)
        .map((leaf, index) => {
          const source = inlineText(leaf, evidence)
          const size = new TextEncoder().encode(source).length
          const start = index === 0 ? span.start.utf8_offset : 0
          const end = index === last - first ? span.end.utf8_offset : size
          if (leaf.type === 'evidence_value' && start === 0 && end === size)
            return leaf.display_value ?? evidenceDisplayValue(evidence.get(leaf.evidence_id))
          return sliceUtf8(source, start, end) ?? ''
        })
        .join('')
      return [span.span_id, text]
    })
  )
}

/**
 * Build a client-owned, evidence-free document for UI copy that is not an
 * assistant claim (for example an onboarding guide). The result still obeys
 * the same typed document/graph boundary and carries real content digests.
 */
export const createClientTextAnswer = ({
  text,
  documentId,
  runId,
  sessionId,
}: {
  text: string
  documentId: string
  runId: string
  sessionId: string
}): AttributedAnswer => {
  const documentWithoutDigest = {
    schema_version: 2 as const,
    document_id: documentId,
    revision: 1,
    visibility: 'user' as const,
    blocks: [
      {
        type: 'paragraph' as const,
        block_id: `${documentId}_block`,
        inlines: [
          {
            type: 'text' as const,
            node_id: `${documentId}_text`,
            text,
            marks: [],
          },
        ],
      },
    ],
    plain_text: text,
  }
  const document: AnswerDocument = {
    ...documentWithoutDigest,
    digest: sha256Hex(canonicalJsonString(documentWithoutDigest)),
  }
  const graphWithoutHash = {
    schema_version: 4 as const,
    graph_id: `${documentId}_graph`,
    run_id: runId,
    session_id: sessionId,
    document_id: documentId,
    revision: 1,
    sources: [],
    evidence: [],
    evidence_spans: [],
    claims: [],
    answer_spans: [],
    sentence_spans: [],
    citation_groups: [],
    edges: [],
    assessments: [],
    formulas: [],
    issues: [],
    metrics: [],
  }
  const attribution: AttributionGraphSnapshot = {
    ...graphWithoutHash,
    graph_hash: sha256Hex(canonicalJsonString(graphWithoutHash)),
  }
  return parseAttributedAnswer({ document, attribution })
}

export const collectDocumentReferences = (document: AnswerDocument) => {
  const artifactIds = new Set<string>()
  const proposalGroupIds = new Set<string>()
  walkBlocks(document.blocks, (block) => {
    if (block.type === 'artifact_ref') artifactIds.add(block.artifact_id)
    if (block.type === 'proposal_ref') proposalGroupIds.add(block.group_id)
  })
  return { artifactIds, proposalGroupIds }
}

const issue = (ctx: z.RefinementCtx, message: string, path: Array<string | number> = []) =>
  ctx.addIssue({ code: z.ZodIssueCode.custom, message, path })

const uniqueIndex = <T>(
  values: T[],
  idOf: (value: T) => string,
  label: string,
  ctx: z.RefinementCtx
): Map<string, T> => {
  const index = new Map<string, T>()
  for (const value of values) {
    const id = idOf(value)
    if (index.has(id)) issue(ctx, `Duplicate ${label} "${id}"`)
    index.set(id, value)
  }
  return index
}

const walkBlocks = (blocks: AnswerBlock[], visit: (block: AnswerBlock) => void): void => {
  for (const block of blocks) {
    visit(block)
    if (block.type === 'blockquote') walkBlocks(block.blocks, visit)
    if (block.type === 'list') {
      for (const item of block.items) walkBlocks(item.blocks, visit)
    }
  }
}

const blockInlineContainers = (
  block: AnswerBlock
): Array<{ containerId: string; inlines: InlineNode[] }> => {
  if (block.type === 'paragraph' || block.type === 'heading' || block.type === 'notice') {
    return [{ containerId: block.block_id, inlines: block.inlines }]
  }
  if (block.type === 'table') {
    return [...block.header, ...block.rows.flat()].map((cell) => ({
      containerId: cell.cell_id,
      inlines: cell.inlines,
    }))
  }
  return []
}

const inlineText = (
  inline: InlineNode,
  evidenceIndex: ReadonlyMap<string, EvidenceItem>
): string => {
  if (inline.type === 'text' || inline.type === 'link') return inline.text
  if (inline.type === 'evidence_value')
    return inline.display_value ?? evidenceIndex.get(inline.evidence_id)?.display_value ?? ''
  if (inline.type === 'inline_math') return inline.value
  if (inline.type === 'soft_break' || inline.type === 'hard_break') return '\n'
  return ''
}

const tableClaimContexts = (
  blocks: AnswerBlock[],
  evidence: Map<string, EvidenceItem>
): Map<string, string> => {
  const contexts = new Map<string, string>()
  const visible = (inlines: InlineNode[]) =>
    inlines
      .map((node) => inlineText(node, evidence))
      .join('')
      .trim()
  const visit = (sequence: AnswerBlock[], inheritedHeading = '') => {
    let heading = inheritedHeading
    for (const block of sequence) {
      if (block.type === 'heading') heading = visible(block.inlines)
      else if (block.type === 'list') for (const item of block.items) visit(item.blocks, heading)
      else if (block.type === 'blockquote') visit(block.blocks, heading)
      else if (block.type === 'table') {
        const headers = block.header.map((cell) => visible(cell.inlines))
        for (const row of block.rows) {
          const axes = row.filter(
            (cell) =>
              !cell.inlines.some(
                (node) =>
                  node.type === 'evidence_value' && evidence.get(node.evidence_id)?.quantity != null
              )
          )
          row.forEach((cell, index) => {
            const column = headers[index] ?? ''
            const context = [
              ...(heading ? [`section: ${heading}`] : []),
              ...(column ? [`column: ${column}`] : []),
              ...axes
                .filter((axis) => axis.cell_id !== cell.cell_id)
                .map((axis) => visible(axis.inlines))
                .filter(Boolean)
                .map((axis) => `row: ${axis}`),
            ]
            contexts.set(cell.cell_id, context.length ? `[${context.join('; ')}] ` : '')
          })
        }
      }
    }
  }
  visit(blocks)
  return contexts
}

const sliceUtf8 = (value: string, start: number, end: number): string | null => {
  const encoded = new TextEncoder().encode(value)
  if (start > end || end > encoded.length) return null
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(encoded.slice(start, end))
  } catch {
    return null
  }
}

const validateClosure = (answer: AttributedAnswer, ctx: z.RefinementCtx): void => {
  const { document, attribution } = answer
  if (document.document_id !== attribution.document_id)
    issue(ctx, 'Document id does not match graph')
  if (document.revision !== attribution.revision)
    issue(ctx, 'Document revision does not match graph')

  const sourceIndex = uniqueIndex(
    attribution.sources,
    (source) => source.source_id,
    'source id',
    ctx
  )
  const evidenceIndex = uniqueIndex(
    attribution.evidence,
    (item) => item.evidence_id,
    'evidence id',
    ctx
  )
  const evidenceSpanIndex = uniqueIndex(
    attribution.evidence_spans,
    (span) => span.span_id,
    'evidence span id',
    ctx
  )
  const claimIndex = uniqueIndex(attribution.claims, (claim) => claim.claim_id, 'claim id', ctx)
  const answerSpanIndex = uniqueIndex(
    attribution.answer_spans,
    (span) => span.span_id,
    'answer span id',
    ctx
  )
  const sentenceSpanIndex = uniqueIndex(
    attribution.sentence_spans,
    (span) => span.span_id,
    'sentence span id',
    ctx
  )
  const citationGroupIndex = uniqueIndex(
    attribution.citation_groups,
    (group) => group.citation_group_id,
    'citation group id',
    ctx
  )
  const edgeIndex = uniqueIndex(attribution.edges, (edge) => edge.edge_id, 'edge id', ctx)
  const formulaIndex = uniqueIndex(
    attribution.formulas,
    (formula) => formula.formula_id,
    'formula id',
    ctx
  )

  for (const span of attribution.evidence_spans) {
    const source = sourceIndex.get(span.source_id)
    if (!source)
      issue(ctx, `Evidence span "${span.span_id}" references unknown source "${span.source_id}"`)
    if (source && source.source_revision !== span.source_revision)
      issue(ctx, `Evidence span "${span.span_id}" has a source revision mismatch`)
  }
  for (const evidence of attribution.evidence) {
    for (const spanId of evidence.source_span_ids) {
      if (!evidenceSpanIndex.has(spanId))
        issue(ctx, `Evidence "${evidence.evidence_id}" references unknown source span "${spanId}"`)
    }
  }

  const blockIds = new Set<string>()
  const leafToLocation = new Map<string, { blockId: string; containerId: string }>()
  const containerLeaves = new Map<string, Array<{ leafId: string; text: string }>>()
  const mentions = new Map<string, { evidenceIds: Set<string>; claimId: string; edgeId: string }>()
  const textNodes = new Map<string, Extract<InlineNode, { type: 'text' }>>()
  const textTargets = new Map<string, { evidenceId: string; claimId: string; edgeId: string }>()
  for (const edge of attribution.edges) {
    for (const binding of edge.bindings) {
      for (const nodeId of binding.value_mention_ids) {
        textTargets.set(nodeId, { evidenceId: binding.evidence_id, claimId: edge.claim_id, edgeId: edge.edge_id })
      }
    }
  }
  const terminalCitations = new Map<string, string>()
  walkBlocks(document.blocks, (block) => {
    if (blockIds.has(block.block_id)) issue(ctx, `Duplicate answer block id "${block.block_id}"`)
    blockIds.add(block.block_id)
    for (const { containerId, inlines } of blockInlineContainers(block)) {
      for (const inline of inlines) {
        if (leafToLocation.has(inline.node_id))
          issue(ctx, `Duplicate answer leaf id "${inline.node_id}"`)
        leafToLocation.set(inline.node_id, { blockId: block.block_id, containerId })
        containerLeaves.set(containerId, [
          ...(containerLeaves.get(containerId) ?? []),
          { leafId: inline.node_id, text: inlineText(inline, evidenceIndex) },
        ])
        if (inline.type === 'terminal_citation') {
          if (terminalCitations.has(inline.citation_group_id))
            issue(ctx, `Duplicate terminal citation "${inline.citation_group_id}"`)
          terminalCitations.set(inline.citation_group_id, inline.node_id)
          continue
        }
        if (inline.type === 'text') textNodes.set(inline.node_id, inline)
        if (inline.type !== 'evidence_value') continue
        if (mentions.has(inline.mention_id))
          issue(ctx, `Duplicate mention id "${inline.mention_id}"`)
        mentions.set(inline.mention_id, {
          evidenceIds: new Set([inline.evidence_id]),
          claimId: inline.claim_id,
          edgeId: inline.edge_id,
        })
      }
    }
  })

  for (const [nodeId, target] of textTargets) {
    const inline = textNodes.get(nodeId)
    if (!inline || mentions.has(nodeId)) continue
    if (inline.text !== evidenceIndex.get(target.evidenceId)?.display_value)
      issue(ctx, `Bound text "${nodeId}" differs from its source value`)
    mentions.set(nodeId, { evidenceIds: new Set([target.evidenceId]), claimId: target.claimId, edgeId: target.edgeId })
  }

  for (const claim of attribution.claims) {
    if (!answerSpanIndex.has(claim.answer_span_id))
      issue(ctx, `Claim "${claim.claim_id}" references unknown answer span`)
  }
  const tableContexts = tableClaimContexts(document.blocks, evidenceIndex)
  for (const span of attribution.answer_spans) {
    if (!claimIndex.has(span.claim_id))
      issue(ctx, `Answer span "${span.span_id}" references unknown claim`)
    for (const point of [span.start, span.end]) {
      const location = leafToLocation.get(point.leaf_id)
      if (location?.blockId !== point.block_id || location.containerId !== point.container_id)
        issue(ctx, `Answer span "${span.span_id}" points outside its block`)
    }
    const leaves = containerLeaves.get(span.start.container_id) ?? []
    const startIndex = leaves.findIndex((leaf) => leaf.leafId === span.start.leaf_id)
    const endIndex = leaves.findIndex((leaf) => leaf.leafId === span.end.leaf_id)
    if (startIndex < 0 || endIndex < startIndex) {
      issue(ctx, `Answer span "${span.span_id}" has invalid leaf ordering`)
      continue
    }
    const rendered: string[] = []
    let invalidOffset = false
    for (let index = startIndex; index <= endIndex; index += 1) {
      const leaf = leaves[index]
      const encodedLength = new TextEncoder().encode(leaf.text).length
      const start = index === startIndex ? span.start.utf8_offset : 0
      const end = index === endIndex ? span.end.utf8_offset : encodedLength
      const sliced = sliceUtf8(leaf.text, start, end)
      if (sliced === null) {
        invalidOffset = true
        break
      }
      rendered.push(sliced)
    }
    if (invalidOffset) {
      issue(ctx, `Answer span "${span.span_id}" has an invalid UTF-8 offset`)
      continue
    }
    if (rendered.join('') !== span.quote)
      issue(ctx, `Answer span "${span.span_id}" quote differs from the document`)
    const claim = claimIndex.get(span.claim_id)
    if (
      claim &&
      claim.claim_text !== span.quote &&
      claim.claim_text !== `${tableContexts.get(span.start.container_id) ?? ''}${span.quote}`
    )
      issue(ctx, `Claim "${claim.claim_id}" text differs from its answer span`)
  }

  if (
    terminalCitations.size !== citationGroupIndex.size ||
    [...terminalCitations.keys()].some((groupId) => !citationGroupIndex.has(groupId))
  ) {
    issue(ctx, 'Terminal citation nodes and citation groups differ')
  }
  for (const group of attribution.citation_groups) {
    const sentenceSpan = sentenceSpanIndex.get(group.sentence_span_id)
    if (!sentenceSpan || sentenceSpan.citation_group_id !== group.citation_group_id) {
      issue(ctx, `Citation group "${group.citation_group_id}" has no reciprocal sentence span`)
      continue
    }
    for (const point of [sentenceSpan.start, sentenceSpan.end]) {
      const location = leafToLocation.get(point.leaf_id)
      if (location?.blockId !== point.block_id || location.containerId !== point.container_id)
        issue(ctx, `Sentence span "${sentenceSpan.span_id}" points outside its container`)
    }
    const leaves = containerLeaves.get(sentenceSpan.start.container_id) ?? []
    const startIndex = leaves.findIndex((leaf) => leaf.leafId === sentenceSpan.start.leaf_id)
    const endIndex = leaves.findIndex((leaf) => leaf.leafId === sentenceSpan.end.leaf_id)
    const rendered: string[] = []
    if (startIndex < 0 || endIndex < startIndex) {
      issue(ctx, `Sentence span "${sentenceSpan.span_id}" has invalid leaf ordering`)
    } else {
      for (let index = startIndex; index <= endIndex; index += 1) {
        const leaf = leaves[index]
        const encodedLength = new TextEncoder().encode(leaf.text).length
        const start = index === startIndex ? sentenceSpan.start.utf8_offset : 0
        const end = index === endIndex ? sentenceSpan.end.utf8_offset : encodedLength
        const sliced = sliceUtf8(leaf.text, start, end)
        if (sliced === null) {
          issue(ctx, `Sentence span "${sentenceSpan.span_id}" has invalid UTF-8 offsets`)
          break
        }
        rendered.push(sliced)
      }
      if (rendered.join('') !== sentenceSpan.quote)
        issue(ctx, `Sentence span "${sentenceSpan.span_id}" quote differs from the document`)
    }
    for (const claimId of group.claim_ids) {
      if (!claimIndex.has(claimId))
        issue(ctx, `Citation group "${group.citation_group_id}" references unknown claim`)
    }
    for (const edgeId of group.edge_ids) {
      const edge = edgeIndex.get(edgeId)
      if (!edge) {
        issue(ctx, `Citation group "${group.citation_group_id}" references unknown edge`)
        continue
      }
      if (!group.claim_ids.includes(edge.claim_id))
        issue(ctx, `Citation group "${group.citation_group_id}" contains another claim's edge`)
    }
  }

  for (const edge of attribution.edges) {
    if (!claimIndex.has(edge.claim_id))
      issue(ctx, `Edge "${edge.edge_id}" references unknown claim`)
    if (edge.formula_id && !formulaIndex.has(edge.formula_id))
      issue(ctx, `Edge "${edge.edge_id}" references unknown formula`)
    for (const binding of edge.bindings) {
      if (!evidenceIndex.has(binding.evidence_id))
        issue(ctx, `Edge "${edge.edge_id}" references unknown evidence "${binding.evidence_id}"`)
      for (const spanId of binding.evidence_span_ids) {
        if (!evidenceSpanIndex.has(spanId))
          issue(ctx, `Edge "${edge.edge_id}" references unknown evidence span "${spanId}"`)
        const evidence = evidenceIndex.get(binding.evidence_id)
        if (evidence && !evidence.source_span_ids.includes(spanId))
          issue(ctx, `Edge "${edge.edge_id}" localizes outside evidence "${binding.evidence_id}"`)
      }
      for (const mentionId of binding.value_mention_ids) {
        const mention = mentions.get(mentionId)
        if (!mention) {
          issue(ctx, `Edge "${edge.edge_id}" references unknown mention "${mentionId}"`)
        } else if (
          mention.claimId !== edge.claim_id ||
          mention.edgeId !== edge.edge_id
        ) {
          issue(ctx, `Edge "${edge.edge_id}" and mention "${mentionId}" disagree`)
        }
      }
    }
  }

  for (const [mentionId, mention] of mentions) {
    for (const evidenceId of mention.evidenceIds) {
      if (!evidenceIndex.has(evidenceId))
        issue(ctx, `Mention "${mentionId}" references unknown evidence "${evidenceId}"`)
    }
    if (!claimIndex.has(mention.claimId))
      issue(ctx, `Mention "${mentionId}" references unknown claim`)
    const edge = edgeIndex.get(mention.edgeId)
    if (!edge || edge.claim_id !== mention.claimId) {
      issue(ctx, `Mention "${mentionId}" references an invalid edge`)
      continue
    }
    const boundEvidence = new Set(
      edge.bindings
        .filter((binding) => binding.value_mention_ids.includes(mentionId))
        .map((binding) => binding.evidence_id)
    )
    for (const evidenceId of mention.evidenceIds) {
      if (!boundEvidence.has(evidenceId))
        issue(ctx, `Mention "${mentionId}" is not bound to evidence "${evidenceId}" by its edge`)
    }
  }

  const authoritativeClaims = new Set<string>()
  uniqueIndex(
    attribution.assessments,
    (assessment) => assessment.assessment_id,
    'assessment id',
    ctx
  )
  for (const assessment of attribution.assessments) {
    if (!claimIndex.has(assessment.claim_id))
      issue(ctx, `Assessment "${assessment.assessment_id}" references unknown claim`)
    if (assessment.authoritative) authoritativeClaims.add(assessment.claim_id)
    for (const edgeId of assessment.edge_ids) {
      if (!edgeIndex.has(edgeId))
        issue(ctx, `Assessment "${assessment.assessment_id}" references unknown edge "${edgeId}"`)
    }
  }
  for (const claim of attribution.claims) {
    if (claim.verifiability === 'verifiable' && !authoritativeClaims.has(claim.claim_id)) {
      issue(ctx, `Verifiable claim "${claim.claim_id}" has no authoritative assessment`)
    }
  }
  for (const formula of attribution.formulas) {
    if (!evidenceIndex.has(formula.output_evidence_id))
      issue(ctx, `Formula "${formula.formula_id}" has unknown output evidence`)
    for (const evidenceId of formula.input_evidence_ids) {
      if (!evidenceIndex.has(evidenceId))
        issue(ctx, `Formula "${formula.formula_id}" has unknown input evidence "${evidenceId}"`)
    }
  }
}
