import { describe, expect, it } from 'vitest'

import { EVIDENCE_WIRE_KEYS_BY_SCHEMA } from '@/shared/api/attribution'
import openApiContract from '@/shared/api/openapi.json'
import { RuntimeStreamEventSchema, safeParseRuntimeStreamEvent } from '@/shared/api/sse'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { createRuntimeEventProjectionState, projectRuntimeEvent } from '../runtimeEventProjector'

describe('typed answer runtime contract', () => {
  it('keeps strict frontend evidence value parsers aligned with OpenAPI', () => {
    const openApiWireKeys = {
      CanonicalLiteral: Object.keys(
        openApiContract.components.schemas.CanonicalLiteral.properties
      ).sort(),
      CanonicalQuantity: Object.keys(
        openApiContract.components.schemas.CanonicalQuantity.properties
      ).sort(),
      EvidenceItem: Object.keys(openApiContract.components.schemas.EvidenceItem.properties).sort(),
      LiteralSemanticKey: Object.keys(
        openApiContract.components.schemas.LiteralSemanticKey.properties
      ).sort(),
      QuantityPresentationTransform: Object.keys(
        openApiContract.components.schemas.QuantityPresentationTransform.properties
      ).sort(),
      QuantitySemanticKey: Object.keys(
        openApiContract.components.schemas.QuantitySemanticKey.properties
      ).sort(),
    }

    expect(openApiWireKeys).toEqual(EVIDENCE_WIRE_KEYS_BY_SCHEMA)
  })

  it('accepts final events serialized by the backend with exclude_none', () => {
    const answer = attributedAnswerFixture('Hi!', {
      runId: 'run-hi',
      sessionId: 'session-hi',
    })
    const answerDocumentEvent = {
      event: 'answer_document',
      run_id: 'run-hi',
      sequence: 1,
      node: 'finalize',
      document: answer.document,
      attribution: {
        ...answer.attribution,
        document_id: answer.document.document_id,
        sources: [
          {
            source_id: 'source-ledger',
            source_kind: 'ledger',
            title: 'Ledger transactions',
            source_revision: 'ledger-v1',
            captured_at: null,
            uri: null,
            content_hash: 'a'.repeat(64),
            metadata: {},
          },
        ],
        evidence: [
          {
            evidence_id: 'evidence-transaction-date',
            origin_run_id: 'run-hi',
            origin_call_id: 'call-ledger',
            tool_name: 'ledger_transactions_query',
            source: 'ledger',
            kind: 'fact',
            label: 'Transaction date',
            display_value: '2026-07-05',
            quantity: null,
            literal: {
              lexical_value: '2026-07-05',
              datatype: 'date',
              semantic_key: {
                field_id: 'transaction_date',
                entity_id: 'transaction:tx-1',
                period_id: '2026-07-05',
                scenario_id: null,
              },
            },
            source_revision: 'ledger-v1',
            locator: 'items.0.transaction_date',
            captured_at: null,
            confidence: 1,
            source_authority: 'current_run_live',
            presentations: [],
            fingerprint: 'a'.repeat(64),
            source_span_ids: ['source-span-transaction-date'],
            metadata: {},
          },
        ],
        evidence_spans: [
          {
            kind: 'structured',
            span_id: 'source-span-transaction-date',
            source_id: 'source-ledger',
            source_revision: 'ledger-v1',
            locator: 'items.0.transaction_date',
            record_key: 'tx-1',
            value_hash: 'a'.repeat(64),
          },
        ],
        claims: [
          {
            claim_id: 'claim-hi',
            ordinal: 0,
            claim_text: 'Hi!',
            answer_span_id: 'span-hi',
            claim_type: 'qualitative',
            verifiability: 'interpretive',
            polarity: 'positive',
          },
        ],
        answer_spans: [
          {
            span_id: 'span-hi',
            claim_id: 'claim-hi',
            start: {
              container_id: 'block_1',
              block_id: 'block_1',
              leaf_id: 'node_1',
              utf8_offset: 0,
              affinity: 'before',
            },
            end: {
              container_id: 'block_1',
              block_id: 'block_1',
              leaf_id: 'node_1',
              utf8_offset: 3,
              affinity: 'after',
            },
            quote: 'Hi!',
            quote_hash: 'a'.repeat(64),
          },
        ],
        assessments: [
          {
            assessment_id: 'assessment-hi',
            claim_id: 'claim-hi',
            status: 'interpretive',
            edge_ids: [],
            confidence: 1,
            reason_codes: ['SEMANTIC_CHECK_PENDING'],
            authoritative: true,
          },
        ],
        metrics: [{ name: 'claim_coverage', numerator: 0, denominator: 0, value: '1' }],
      },
    }

    const runCompletedEvent = {
      event: 'run_completed',
      run_id: 'run-hi',
      sequence: 2,
      node: 'finalize',
      output: {
        document: answerDocumentEvent.document,
        attribution: answerDocumentEvent.attribution,
        artifacts: [],
        duration_ms: 1,
        provider_model: 'glm',
        provider_attempts: {
          started: 1,
          completed: 1,
          failed: 0,
          cancelled: 0,
          retried: 0,
          in_flight: 0,
          usage_reported_attempts: 1,
          usage_missing_attempts: 0,
          unknown_usage_attempts: 0,
          usage: {
            input_tokens: 81,
            cached_input_tokens: 0,
            output_tokens: 13,
            reasoning_tokens: 0,
          },
          provider_usage_evaluable: true,
        },
      },
    }

    expect(safeParseRuntimeStreamEvent(answerDocumentEvent)).toEqual(
      expect.objectContaining({ success: true })
    )
    expect(safeParseRuntimeStreamEvent(runCompletedEvent)).toEqual(
      expect.objectContaining({ success: true })
    )
  })

  it('projects answer_document and commits the identical graph from run_completed', () => {
    const answer = attributedAnswerFixture('Cash runway is stable.')
    const answerEvent = RuntimeStreamEventSchema.parse({
      event: 'answer_document',
      run_id: 'run-typed',
      sequence: 10,
      node: 'finalize',
      ...answer,
    })
    const projected = projectRuntimeEvent(answerEvent, createRuntimeEventProjectionState())

    expect(projected.effects).toContainEqual({ type: 'answer_document', ...answer })
    expect(projected.state.pendingDocument?.plain_text).toBe('Cash runway is stable.')

    const completedEvent = RuntimeStreamEventSchema.parse({
      event: 'run_completed',
      run_id: 'run-typed',
      sequence: 11,
      node: 'finalize',
      output: {
        ...answer,
        artifacts: [],
        usage: null,
        duration_ms: 42,
        provider_model: 'model',
      },
    })
    const completed = projectRuntimeEvent(completedEvent, projected.state)
    expect(completed.terminal).toBe('completed')
    expect(completed.state.hasCommittedAnswer).toBe(true)
    expect(completed.effects).toContainEqual(
      expect.objectContaining({
        type: 'assistant_done',
        interactionId: 'run-typed',
        document: answer.document,
        attribution: answer.attribution,
      })
    )
  })

  it('rejects the removed answer_delta transport contract', () => {
    expect(
      RuntimeStreamEventSchema.safeParse({
        event: 'answer_delta',
        run_id: 'run-typed',
        sequence: 10,
        delta: 'legacy token stream',
      }).success
    ).toBe(false)
  })
})
