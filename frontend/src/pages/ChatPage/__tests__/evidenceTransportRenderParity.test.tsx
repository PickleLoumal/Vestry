import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'
import { RuntimeStreamEventSchema } from '@/shared/api/streaming'
import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import type { CanonicalChatNotification, ChatTurnWire } from '@/shared/api/ws'
import { type AttributedAnswer, parseAttributedAnswer, attributedAnswerDisplayText } from '@vestry/runtime-contracts'
import { ChatTranscriptStore } from '../chatTranscriptStore'
import type { ChatMessage } from '../types'

const HASH = 'a'.repeat(64)
const RUN_ID = 'run-stage8-transport'
const SESSION_ID = 'session-stage8-transport'
const BOUND_VALUE = 'HKD 40,000'
const UNBOUND_VALUE = 'HKD 12,345'
const PLAIN_TEXT = 'Verified balance is HKD 40,000 while the planning estimate is HKD 12,345.'

const richNumericAnswer = (): AttributedAnswer =>
  // biome-ignore lint/style/useNamingConvention: fixture mirrors the backend runtime contract.
  parseAttributedAnswer({
    document: {
      schema_version: 2,
      document_id: 'doc-stage8-transport',
      revision: 1,
      visibility: 'user',
      blocks: [
        {
          type: 'paragraph',
          block_id: 'block-stage8-transport',
          inlines: [
            {
              type: 'text',
              node_id: 'node-bound-prefix',
              text: 'Verified balance is ',
              marks: [],
            },
            {
              type: 'evidence_value',
              node_id: 'node-bound-value',
              mention_id: 'mention-bound-value',
              evidence_id: 'evidence-bound-value',
              claim_id: 'claim-bound-value',
              edge_id: 'edge-bound-value',
              marks: [],
            },
            {
              type: 'text',
              node_id: 'node-unbound-value',
              text: ' while the planning estimate is HKD 12,345.',
              marks: [],
            },
          ],
        },
      ],
      plain_text: PLAIN_TEXT,
      digest: HASH,
    },
    attribution: {
      schema_version: 4,
      graph_id: 'graph-stage8-transport',
      run_id: RUN_ID,
      session_id: SESSION_ID,
      document_id: 'doc-stage8-transport',
      revision: 1,
      sources: [
        {
          source_id: 'source-stage8-ledger',
          source_kind: 'ledger',
          title: 'Stage 8 frozen ledger snapshot',
          source_revision: 'ledger-stage8:1',
          captured_at: '2026-07-29T10:00:00Z',
          uri: null,
          content_hash: HASH,
          metadata: {},
        },
      ],
      evidence: [
        {
          evidence_id: 'evidence-bound-value',
          origin_run_id: RUN_ID,
          origin_call_id: 'call-stage8-balance',
          tool_name: 'quant_get_balance',
          source: 'ledger',
          kind: 'fact',
          label: 'Verified balance',
          display_value: BOUND_VALUE,
          quantity: {
            decimal_value: '40000',
            dimension: 'currency',
            canonical_unit: 'HKD',
            currency: 'HKD',
            per_unit: null,
            measure: 'balance',
            entity_scope: 'stage8-account',
            temporal_scope: '2026-07-29',
            aggregation: 'current',
            scenario_id: null,
            semantic_key: {
              metric_id: 'balance',
              entity_id: 'stage8-account',
              period_id: '2026-07-29',
              aggregation: 'current',
              scenario_id: null,
              canonical_unit: 'HKD',
            },
          },
          source_revision: 'ledger-stage8:1',
          locator: 'balances.stage8-account',
          captured_at: '2026-07-29T10:00:00Z',
          confidence: 1,
          source_authority: 'current_run_live',
          presentations: [
            {
              transform_id: 'pt_stage8_identity',
              operation: 'identity',
              display_decimal: '40000',
              canonical_unit: 'HKD',
              quantum: '1',
              rounding_mode: 'ROUND_HALF_EVEN',
              notation_scale: '1',
            },
          ],
          source_span_ids: ['source-span-bound-value'],
          metadata: {},
        },
      ],
      evidence_spans: [
        {
          kind: 'structured',
          span_id: 'source-span-bound-value',
          source_id: 'source-stage8-ledger',
          source_revision: 'ledger-stage8:1',
          locator: 'balances.stage8-account',
          record_key: 'stage8-account',
        },
      ],
      claims: [
        {
          claim_id: 'claim-bound-value',
          ordinal: 0,
          claim_text: 'Verified balance is HKD 40,000',
          answer_span_id: 'answer-span-bound-value',
          claim_type: 'numeric',
          verifiability: 'verifiable',
          entity_scope: 'stage8-account',
          temporal_scope: '2026-07-29',
          polarity: 'positive',
        },
        {
          claim_id: 'claim-unbound-value',
          ordinal: 1,
          claim_text: 'while the planning estimate is HKD 12,345.',
          answer_span_id: 'answer-span-unbound-value',
          claim_type: 'numeric',
          verifiability: 'verifiable',
          entity_scope: 'planning-scenario',
          temporal_scope: null,
          polarity: 'positive',
        },
      ],
      answer_spans: [
        {
          span_id: 'answer-span-bound-value',
          claim_id: 'claim-bound-value',
          start: {
            block_id: 'block-stage8-transport',
            container_id: 'block-stage8-transport',
            leaf_id: 'node-bound-prefix',
            utf8_offset: 0,
            affinity: 'before',
          },
          end: {
            block_id: 'block-stage8-transport',
            container_id: 'block-stage8-transport',
            leaf_id: 'node-bound-value',
            utf8_offset: 10,
            affinity: 'after',
          },
          quote: 'Verified balance is HKD 40,000',
          quote_hash: HASH,
        },
        {
          span_id: 'answer-span-unbound-value',
          claim_id: 'claim-unbound-value',
          start: {
            block_id: 'block-stage8-transport',
            container_id: 'block-stage8-transport',
            leaf_id: 'node-unbound-value',
            utf8_offset: 1,
            affinity: 'before',
          },
          end: {
            block_id: 'block-stage8-transport',
            container_id: 'block-stage8-transport',
            leaf_id: 'node-unbound-value',
            utf8_offset: 43,
            affinity: 'after',
          },
          quote: 'while the planning estimate is HKD 12,345.',
          quote_hash: HASH,
        },
      ],
      sentence_spans: [],
      citation_groups: [],
      edges: [
        {
          edge_id: 'edge-bound-value',
          claim_id: 'claim-bound-value',
          relation: 'supports',
          support_mode: 'direct',
          bindings: [
            {
              evidence_id: 'evidence-bound-value',
              value_mention_ids: ['mention-bound-value'],
              evidence_span_ids: ['source-span-bound-value'],
              role: 'premise',
              necessity: 'necessary',
            },
          ],
          formula_id: null,
          confidence: 1,
          evaluator: 'deterministic',
          explanation: 'Exact canonical balance value.',
        },
      ],
      assessments: [
        {
          assessment_id: 'assessment-bound-value',
          claim_id: 'claim-bound-value',
          status: 'verified_direct',
          edge_ids: ['edge-bound-value'],
          confidence: 1,
          reason_codes: [],
          authoritative: true,
        },
        {
          assessment_id: 'assessment-unbound-value',
          claim_id: 'claim-unbound-value',
          status: 'unsupported',
          edge_ids: [],
          confidence: 0,
          reason_codes: ['BARE_QUANTITY'],
          authoritative: true,
        },
      ],
      formulas: [],
      issues: [
        {
          code: 'BARE_QUANTITY',
          severity: 'warning',
          message: 'The explicit planning estimate has no bound evidence.',
          claim_id: 'claim-unbound-value',
          evidence_id: null,
          mention_id: null,
          span_id: 'answer-span-unbound-value',
        },
      ],
      metrics: [],
      graph_hash: HASH,
    },
  })

const wireEvent = (raw: Record<string, unknown>): RuntimeStreamEvent =>
  RuntimeStreamEventSchema.parse(JSON.parse(JSON.stringify(raw)))

const turn = (status: ChatTurnWire['status']): ChatTurnWire => ({
  id: RUN_ID,
  items: [],
  itemsView: 'full',
  error: null,
  status,
  startedAt: 1,
  completedAt: status === 'inProgress' ? null : 2,
  durationMs: status === 'inProgress' ? null : 1,
})

const canonicalFrames = (
  answer: AttributedAnswer
): Array<CanonicalChatNotification | RuntimeEnvelope> => [
  { type: 'turn/started', threadId: SESSION_ID, turn: turn('inProgress') },
  {
    type: 'item/started',
    threadId: SESSION_ID,
    turnId: RUN_ID,
    startedAtMs: 1,
    item: {
      type: 'userMessage',
      id: 'user-stage8',
      clientId: null,
      content: [{ type: 'text', text: 'Compare the verified balance with the planning estimate.' }],
    },
  },
  {
    globalSeq: 2,
    event: wireEvent({
      event: 'answer_document',
      run_id: RUN_ID,
      sequence: 1,
      node: 'finalize',
      ...answer,
      final_response_identity: {
        response_id: 'response-stage8',
        item_id: 'answer-stage8',
        output_index: 0,
        provider_turn: 0,
        phase: 'final_answer',
      },
    }),
  },
  { type: 'turn/completed', threadId: SESSION_ID, turn: turn('completed') },
]

const strategistMessage = (store: ChatTranscriptStore): ChatMessage => {
  const message = store
    .getSnapshot(SESSION_ID)
    .messages.find((candidate) => candidate.role === 'strategist')
  if (!message?.document || !message.attribution) {
    throw new Error('Expected one canonical strategist answer')
  }
  return message
}

const visibleText = (root: HTMLElement): string => {
  const clone = root.cloneNode(true) as HTMLElement
  for (const hidden of clone.querySelectorAll('[aria-hidden="true"], .invisible')) {
    hidden.remove()
  }
  return clone.textContent ?? ''
}

const renderMetrics = (message: ChatMessage) => {
  if (!message.document || !message.attribution) {
    throw new Error('Expected a typed attributed answer')
  }
  const view = render(
    <AttributedAnswerRenderer
      source={{
        kind: 'canonical',
        itemId: message.document.document_id,
        revealOrigin: 'immediate',
        document: message.document,
        attribution: message.attribution,
      }}
    />
  )
  const text = visibleText(view.container)
  const evidenceValues = Array.from(
    view.container.querySelectorAll<HTMLElement>('[data-evidence-id]')
  ).map((element) => ({
    evidenceId: element.dataset.evidenceId,
    text: visibleText(element),
  }))
  return {
    text,
    numericVisible: [BOUND_VALUE, UNBOUND_VALUE].filter((value) => text.includes(value)).length,
    correctBindings: evidenceValues.filter(
      ({ evidenceId, text: evidenceText }) =>
        evidenceId === 'evidence-bound-value' && evidenceText === BOUND_VALUE
    ).length,
    falseBindings: evidenceValues.filter(({ text: evidenceText }) =>
      evidenceText.includes(UNBOUND_VALUE)
    ).length,
    ellipsisCount: (text.match(/\u2026/g) ?? []).length,
  }
}

describe('rich evidence transport and render parity', () => {
  it('renders the program-owned mention without changing the exact evidence', () => {
    const answer = richNumericAnswer()
    const block = answer.document.blocks[0]
    if (block.type !== 'paragraph') throw new Error('Expected paragraph')
    const value = block.inlines.find((node) => node.type === 'evidence_value')
    if (value?.type !== 'evidence_value') throw new Error('Expected value')
    value.display_value = '4.0万 HKD'
    const view = render(<AttributedAnswerRenderer source={{
      kind: 'canonical', itemId: answer.document.document_id, revealOrigin: 'immediate',
      document: answer.document, attribution: answer.attribution,
    }} />)
    expect(view.container.querySelector('[data-evidence-id]')?.textContent).toBe('4.0万 HKD')
    expect(attributedAnswerDisplayText(answer)).toContain('4.0万 HKD')
    expect(answer.attribution.evidence[0].quantity?.decimal_value).toBe('40000')
    expect(answer.attribution.evidence[0].display_value).toBe(BOUND_VALUE)
  })
  it('keeps bound and explicit unbound numbers visible through live and history paths', () => {
    const answer = richNumericAnswer()
    const frames = canonicalFrames(answer)

    const liveStore = new ChatTranscriptStore()
    liveStore.startLocalTurn(SESSION_ID, {
      requestId: 'request-stage8-live',
      query: 'Compare the verified balance with the planning estimate.',
    })
    let liveCanonicalSeq = 0
    for (const frame of frames) {
      if ('globalSeq' in frame) liveStore.ingestSidecarEnvelope(SESSION_ID, frame)
      else liveStore.ingestCanonical(SESSION_ID, frame, ++liveCanonicalSeq)
    }

    const historyStore = new ChatTranscriptStore()
    historyStore.beginReplay(SESSION_ID)
    let historyCanonicalSeq = 0
    for (const frame of frames) {
      if ('globalSeq' in frame) historyStore.ingestSidecarEnvelope(SESSION_ID, frame)
      else historyStore.ingestCanonical(SESSION_ID, frame, ++historyCanonicalSeq)
    }
    historyStore.completeReplay(SESSION_ID, historyCanonicalSeq)

    const live = strategistMessage(liveStore)
    const hydrated = strategistMessage(historyStore)

    expect(live.document).toEqual(answer.document)
    expect(live.attribution).toEqual(answer.attribution)
    expect(hydrated.document).toEqual(live.document)
    expect(hydrated.attribution).toEqual(live.attribution)
    expect(hydrated.document?.digest).toBe(live.document?.digest)
    expect(hydrated.attribution?.graph_hash).toBe(live.attribution?.graph_hash)
    expect(hydrated.attribution?.evidence_spans).toEqual(live.attribution?.evidence_spans)
    expect(hydrated.attribution?.edges).toEqual(live.attribution?.edges)
    expect(
      hydrated.attribution?.assessments.find(
        (assessment) => assessment.claim_id === 'claim-unbound-value'
      )
    ).toMatchObject({
      status: 'unsupported',
      edge_ids: [],
      reason_codes: ['BARE_QUANTITY'],
    })

    const liveMetrics = renderMetrics(live)
    const hydratedMetrics = renderMetrics(hydrated)

    expect(liveMetrics).toEqual({
      text: PLAIN_TEXT,
      numericVisible: 2,
      correctBindings: 1,
      falseBindings: 0,
      ellipsisCount: 0,
    })
    expect(hydratedMetrics).toEqual(liveMetrics)
  })
})
