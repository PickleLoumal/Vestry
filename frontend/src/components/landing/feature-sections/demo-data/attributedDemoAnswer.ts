import type {
  AnswerBlock,
  AtomicClaim,
  AttributedAnswer,
  AttributionGraphSnapshot,
  CanonicalQuantity,
  ClaimAssessment,
  ClaimEvidenceEdge,
  EvidenceItem,
  InlineNode,
  SourceRecord,
} from '@vestry/runtime-contracts'

const DEMO_HASH = 'd'.repeat(64)
const DEMO_CAPTURED_AT = '2026-06-08T09:30:00Z'
const DEMO_SOURCE_REVISION = 'landing-demo-2026-06-08'

export interface AttributedDemoEvidence {
  evidenceId: string
  label: string
  displayValue: string
  decimalValue?: string
  dimension?: CanonicalQuantity['dimension']
  canonicalUnit?: string
  currency?: string
  source: EvidenceItem['source']
  toolName: string
  locator: string
  sourceTitle?: string
  sourceUri?: string
  temporalScope?: string
  calculationMethod?: string
}

export type AttributedDemoInline =
  | string
  | {
      evidence: AttributedDemoEvidence
      marks?: Array<'strong' | 'emphasis' | 'code' | 'strikethrough'>
    }
  | {
      text: string
      marks: Array<'strong' | 'emphasis' | 'code' | 'strikethrough'>
    }

interface AttributedDemoClaimBlock {
  claimType?: AtomicClaim['claim_type']
  verifiability?: AtomicClaim['verifiability']
  status?: ClaimAssessment['status']
  inlines: AttributedDemoInline[]
}

export type AttributedDemoBlock =
  | ({ type: 'paragraph' } & AttributedDemoClaimBlock)
  | ({ type: 'heading'; level: 1 | 2 | 3 | 4 | 5 | 6 } & AttributedDemoClaimBlock)
  | ({ type: 'notice'; tone: 'info' | 'warning' | 'error' } & AttributedDemoClaimBlock)
  | {
      type: 'list'
      ordered?: boolean
      items: AttributedDemoClaimBlock[]
    }

export interface AttributedDemoAnswerInput {
  id: string
  blocks: AttributedDemoBlock[]
}

interface MutableGraph {
  sources: Map<string, SourceRecord>
  evidence: Map<string, EvidenceItem>
  evidenceSpans: AttributionGraphSnapshot['evidence_spans']
  claims: AtomicClaim[]
  answerSpans: AttributionGraphSnapshot['answer_spans']
  edges: ClaimEvidenceEdge[]
  assessments: ClaimAssessment[]
}

const utf8Length = (value: string): number => new TextEncoder().encode(value).length

const quantityFrom = (evidence: AttributedDemoEvidence): CanonicalQuantity | null => {
  if (!evidence.decimalValue || !evidence.dimension || !evidence.canonicalUnit) return null
  return {
    decimal_value: evidence.decimalValue,
    dimension: evidence.dimension,
    canonical_unit: evidence.canonicalUnit,
    currency: evidence.dimension === 'currency' ? (evidence.currency ?? null) : null,
    per_unit: null,
    measure: null,
    entity_scope: null,
    temporal_scope: evidence.temporalScope ?? null,
    aggregation: null,
    scenario_id: null,
    semantic_role: 'observation',
    semantic_key: null,
  }
}

const registerEvidence = (graph: MutableGraph, evidence: AttributedDemoEvidence): void => {
  if (graph.evidence.has(evidence.evidenceId)) return
  const sourceId = `source_${evidence.evidenceId}`
  const sourceSpanId = `source_span_${evidence.evidenceId}`
  graph.sources.set(sourceId, {
    source_id: sourceId,
    source_kind: evidence.source,
    title: evidence.sourceTitle ?? evidence.label,
    source_revision: DEMO_SOURCE_REVISION,
    captured_at: DEMO_CAPTURED_AT,
    uri: evidence.sourceUri ?? null,
    content_hash: DEMO_HASH,
    metadata: { illustrative: true },
  })
  graph.evidenceSpans.push({
    kind: 'structured',
    span_id: sourceSpanId,
    source_id: sourceId,
    source_revision: DEMO_SOURCE_REVISION,
    locator: evidence.locator,
    record_key: evidence.evidenceId,
    value_hash: DEMO_HASH,
  })
  graph.evidence.set(evidence.evidenceId, {
    evidence_id: evidence.evidenceId,
    origin_run_id: 'run_landing_demo',
    origin_call_id: `call_${evidence.evidenceId}`,
    tool_name: evidence.toolName,
    source: evidence.source,
    kind: evidence.source === 'calc' ? 'calculation' : 'fact',
    label: evidence.label,
    display_value: evidence.displayValue,
    quantity: quantityFrom(evidence),
    literal: null,
    source_authority: null,
    presentations: [],
    source_revision: DEMO_SOURCE_REVISION,
    locator: evidence.locator,
    captured_at: DEMO_CAPTURED_AT,
    confidence: 1,
    fingerprint: DEMO_HASH,
    source_span_ids: [sourceSpanId],
    metadata: {
      illustrative: true,
      ...(evidence.calculationMethod ? { calculation_method: evidence.calculationMethod } : {}),
    },
  })
}

const renderInlineText = (inline: AttributedDemoInline): string => {
  if (typeof inline === 'string') return inline
  if ('evidence' in inline) return inline.evidence.displayValue
  return inline.text
}

const makeClaimBlock = (
  input: AttributedDemoClaimBlock,
  blockId: string,
  graph: MutableGraph
): { inlines: InlineNode[]; plainText: string } => {
  const claimId = `claim_${blockId}`
  const edgeId = `edge_${blockId}`
  const evidenceMentions = new Map<string, string[]>()
  const inlines: InlineNode[] = input.inlines.map((inline, index) => {
    const nodeId = `${blockId}_node_${index + 1}`
    if (typeof inline === 'string') {
      return { type: 'text', node_id: nodeId, text: inline, marks: [] }
    }
    if (!('evidence' in inline)) {
      return { type: 'text', node_id: nodeId, text: inline.text, marks: inline.marks }
    }
    registerEvidence(graph, inline.evidence)
    const mentionId = `${blockId}_mention_${index + 1}`
    evidenceMentions.set(inline.evidence.evidenceId, [
      ...(evidenceMentions.get(inline.evidence.evidenceId) ?? []),
      mentionId,
    ])
    return {
      type: 'evidence_value',
      node_id: nodeId,
      mention_id: mentionId,
      evidence_id: inline.evidence.evidenceId,
      claim_id: claimId,
      edge_id: edgeId,
      marks: inline.marks ?? [],
    }
  })
  const plainText = input.inlines.map(renderInlineText).join('')
  if (evidenceMentions.size === 0 || inlines.length === 0) return { inlines, plainText }

  const answerSpanId = `answer_span_${blockId}`
  const firstLeaf = inlines[0]
  const lastLeaf = inlines[inlines.length - 1]
  const lastText = renderInlineText(input.inlines[input.inlines.length - 1])
  graph.answerSpans.push({
    span_id: answerSpanId,
    claim_id: claimId,
    start: {
      block_id: blockId,
      container_id: blockId,
      leaf_id: firstLeaf.node_id,
      utf8_offset: 0,
      affinity: 'before',
    },
    end: {
      block_id: blockId,
      container_id: blockId,
      leaf_id: lastLeaf.node_id,
      utf8_offset: utf8Length(lastText),
      affinity: 'after',
    },
    quote: plainText,
    quote_hash: DEMO_HASH,
  })
  graph.claims.push({
    claim_id: claimId,
    ordinal: graph.claims.length,
    claim_text: plainText,
    answer_span_id: answerSpanId,
    claim_type: input.claimType ?? 'numeric',
    verifiability: input.verifiability ?? 'verifiable',
    entity_scope: null,
    temporal_scope: null,
    polarity: 'positive',
  })
  const bindings = [...evidenceMentions].map(([evidenceId, mentionIds]) => ({
    evidence_id: evidenceId,
    value_mention_ids: mentionIds,
    evidence_span_ids: [`source_span_${evidenceId}`],
    role: 'premise' as const,
    necessity: 'necessary' as const,
  }))
  graph.edges.push({
    edge_id: edgeId,
    claim_id: claimId,
    relation: 'supports',
    support_mode: bindings.length > 1 ? 'joint' : 'direct',
    bindings,
    formula_id: null,
    confidence: 1,
    evaluator: 'landing_demo_author',
    explanation: 'Illustrative evidence authored with the landing-page answer.',
  })
  graph.assessments.push({
    assessment_id: `assessment_${blockId}`,
    claim_id: claimId,
    status: input.status ?? 'verified_direct',
    edge_ids: [edgeId],
    confidence: 1,
    reason_codes: ['demo_contract_closed'],
    authoritative: true,
  })
  return { inlines, plainText }
}

export const createAttributedDemoAnswer = ({
  id,
  blocks: blockInputs,
}: AttributedDemoAnswerInput): AttributedAnswer => {
  const graph: MutableGraph = {
    sources: new Map(),
    evidence: new Map(),
    evidenceSpans: [],
    claims: [],
    answerSpans: [],
    edges: [],
    assessments: [],
  }
  const plainTextParts: string[] = []
  let sequence = 0
  const nextBlockId = () => {
    sequence += 1
    return `${id}_block_${sequence}`
  }
  const blocks: AnswerBlock[] = blockInputs.map((blockInput) => {
    const blockId = nextBlockId()
    if (blockInput.type === 'list') {
      const items = blockInput.items.map((item, itemIndex) => {
        const itemBlockId = nextBlockId()
        const built = makeClaimBlock(item, itemBlockId, graph)
        plainTextParts.push(built.plainText)
        return {
          item_id: `${blockId}_item_${itemIndex + 1}`,
          blocks: [{ type: 'paragraph' as const, block_id: itemBlockId, inlines: built.inlines }],
        }
      })
      return {
        type: 'list',
        block_id: blockId,
        ordered: blockInput.ordered ?? false,
        start: blockInput.ordered ? 1 : null,
        items,
      }
    }
    const built = makeClaimBlock(blockInput, blockId, graph)
    plainTextParts.push(built.plainText)
    if (blockInput.type === 'heading') {
      return {
        type: 'heading',
        block_id: blockId,
        level: blockInput.level,
        inlines: built.inlines,
      }
    }
    if (blockInput.type === 'notice') {
      return {
        type: 'notice',
        block_id: blockId,
        tone: blockInput.tone,
        inlines: built.inlines,
      }
    }
    return { type: 'paragraph', block_id: blockId, inlines: built.inlines }
  })

  const documentId = `landing_${id}`
  return {
    document: {
      schema_version: 2,
      document_id: documentId,
      revision: 1,
      visibility: 'user',
      blocks,
      plain_text: plainTextParts.join('\n'),
      digest: DEMO_HASH,
    },
    attribution: {
      schema_version: 3,
      graph_id: `landing_graph_${id}`,
      run_id: 'run_landing_demo',
      session_id: 'session_landing_demo',
      document_id: documentId,
      revision: 1,
      sources: [...graph.sources.values()],
      evidence: [...graph.evidence.values()],
      evidence_spans: graph.evidenceSpans,
      claims: graph.claims,
      answer_spans: graph.answerSpans,
      sentence_spans: [],
      citation_groups: [],
      edges: graph.edges,
      assessments: graph.assessments,
      formulas: [],
      issues: [],
      metrics: [],
      graph_hash: DEMO_HASH,
    },
  }
}
