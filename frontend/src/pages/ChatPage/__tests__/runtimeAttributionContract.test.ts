import { sha256 } from '@noble/hashes/sha256'
import { bytesToHex } from '@noble/hashes/utils'
import { describe, expect, it } from 'vitest'

import openApiContract from '@/shared/api/openapi.json'
import { RuntimeStreamEventSchema, safeParseRuntimeStreamEvent } from '@/shared/api/streaming'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import literalFrontiers from '@/test/fixtures/literalFrontierEvents.json'
import constantFormula from '@/test/fixtures/constantFormula.json'
import {
  AnswerBlockSchema,
  CanonicalLiteralSchema,
  CanonicalQuantitySchema,
  EVIDENCE_WIRE_KEYS_BY_SCHEMA,
  FinalResponseIdentitySchema,
  FormulaRecordSchema,
  ProvenanceLocatorSchema,
  ProviderAttemptSummarySchema,
  canonicalJsonString,
  createClientTextAnswer,
} from '@vestry/runtime-contracts'

const digest = (value: string): string => bytesToHex(sha256(new TextEncoder().encode(value)))

describe('typed answer runtime contract', () => {
  it('accepts a constant decimal expression with the same input cardinality as the server', () => {
    const formula = constantFormula
    expect(FormulaRecordSchema.parse(formula)).toEqual(formula)
    expect(FormulaRecordSchema.safeParse({ ...formula, expression: '' }).success).toBe(false)
    expect(FormulaRecordSchema.safeParse({ ...formula, input_evidence_ids: [''] }).success).toBe(false)
  })
  it('keeps identity and exact literal linkage strict when source text is empty', () => {
    const original = literalFrontiers[0].event
    expect(safeParseRuntimeStreamEvent(original).success).toBe(true)
    for (const key of ['evidence_id', 'origin_run_id', 'origin_call_id', 'source_revision', 'locator']) {
      const event = structuredClone(original)
      Object.assign(event.added[0].item, { [key]: '' })
      expect(safeParseRuntimeStreamEvent(event).success).toBe(false)
    }
    const mismatch = structuredClone(original)
    mismatch.added[0].item.literal.lexical_value = 'different source'
    expect(safeParseRuntimeStreamEvent(mismatch).success).toBe(false)
    for (const datatype of ['boolean', 'null', 'date', 'datetime']) {
      expect(CanonicalLiteralSchema.safeParse({
        ...original.added[0].item.literal, datatype,
      }).success).toBe(false)
    }
  })
  it('retains one shared domain-function collection and output selector', () => {
    const formula = {
      kind: 'domain_function', formula_id: 'pace-projection',
      output_evidence_id: 'forecast', input_evidence_ids: ['pace-inputs'],
      output_path: 'projected_month_end_amount',
    }
    expect(FormulaRecordSchema.parse(formula)).toEqual(formula)
    expect(openApiContract.components.schemas.DomainFunctionDerivationDraft.properties.inputs.minItems).toBe(1)
    expect(openApiContract.components.schemas.EvidenceItem.properties.structured).toBeDefined()
  })
  it('retains the evidence from each independent DISTINCT witness', () => {
    const formula = {
      kind: 'distinct_value', formula_id: 'equal-net', output_evidence_id: 'net',
      input_evidence_ids: ['closed-net', 'partial-net'],
    }
    expect(FormulaRecordSchema.parse(formula)).toEqual(formula)
    expect(FormulaRecordSchema.safeParse({ ...formula, input_evidence_ids: ['one'] }).success).toBe(false)
    expect(openApiContract.components.schemas.DistinctValueDerivationDraft.properties.inputs.minItems).toBe(2)
  })
  it('retains complete input identities for ordered literal aggregates', () => {
    const formula = {
      kind: 'literal_extremum', formula_id: 'earliest-charge',
      output_evidence_id: 'earliest', input_evidence_ids: ['date-a', 'date-b'],
      operation: 'min', evaluator_version: 'arrow-extremum-v1',
    }
    expect(FormulaRecordSchema.parse(formula)).toEqual(formula)
    expect(FormulaRecordSchema.safeParse({ ...formula, input_evidence_ids: [] }).success).toBe(false)
    expect(openApiContract.components.schemas.LiteralExtremumDerivationDraft.properties.operation.enum).toEqual(['min', 'max'])
  })
  it('replays a calendar derivation with one exact source date', () => {
    const formula = {
      kind: 'date_bucket',
      formula_id: 'calendar-month',
      output_evidence_id: 'month-2026-10',
      input_evidence_ids: ['charge-date-2026-10-15'],
      unit: 'month',
      evaluator_version: 'arrow-calendar-v1',
    }
    expect(FormulaRecordSchema.parse(formula)).toEqual(formula)
    expect(FormulaRecordSchema.parse({ ...formula, timezone: 'Asia/Hong_Kong' })).toEqual({
      ...formula,
      timezone: 'Asia/Hong_Kong',
    })
    expect(FormulaRecordSchema.safeParse({ ...formula, timezone: 8 }).success).toBe(false)
    expect(FormulaRecordSchema.safeParse({ ...formula, unit: 'fiscal_year' }).success).toBe(false)
    expect(FormulaRecordSchema.safeParse({ ...formula, input_evidence_ids: [] }).success).toBe(false)
    expect(openApiContract.components.schemas.DateBucketDerivationDraft.properties.unit.enum).toContain(
      'month'
    )
  })
  it('preserves a typed source null without accepting a string as null evidence', () => {
    const literal = {
      datatype: 'null',
      lexical_value: 'null',
      semantic_key: { field_id: 'funding_plan', entity_id: 'goal-1' },
    }
    expect(CanonicalLiteralSchema.parse(literal)).toMatchObject(literal)
    expect(CanonicalLiteralSchema.safeParse({ ...literal, lexical_value: 'None' }).success).toBe(
      false
    )
    expect(openApiContract.components.schemas.CanonicalLiteral.properties.datatype.enum).toContain(
      'null'
    )
  })
  it('preserves a result-backed table identity for replay', () => {
    const block = {
      type: 'table',
      block_id: 't1',
      header: [],
      rows: [],
      result_evidence_id: 'run:call:1',
      result_columns: ['amount'],
    }
    expect(AnswerBlockSchema.parse(block)).toEqual(block)
    expect(AnswerBlockSchema.safeParse({ ...block, unknown: true }).success).toBe(false)
  })
  it('fills nested provider usage defaults when the attempt summary is absent', () => {
    const summary = ProviderAttemptSummarySchema.parse(undefined)
    expect(summary).toEqual({
      started: 0,
      completed: 0,
      failed: 0,
      cancelled: 0,
      retried: 0,
      in_flight: 0,
      usage_reported_attempts: 0,
      usage_missing_attempts: 0,
      unknown_usage_attempts: 0,
      usage: { input_tokens: 0, cached_input_tokens: 0, output_tokens: 0, reasoning_tokens: 0 },
      provider_usage_evaluable: false,
    })
    expect(ProviderAttemptSummarySchema.parse({})).toEqual(summary)
  })

  it('retains native memory citations without accepting unknown identity fields', () => {
    const identity = {
      response_id: 'response-memory',
      item_id: 'answer-memory',
      output_index: 0,
      provider_turn: 1,
      phase: 'final_answer',
      memory_citation: {
        entries: [
          {
            path: 'rollout_summaries/history.md',
            line_start: 10,
            line_end: 26,
            note: 'Historical basis',
          },
        ],
        rollout_ids: ['b4818243-f769-4445-8fcb-d3fc6e4ffd11'],
      },
    }
    expect(FinalResponseIdentitySchema.parse(identity).memory_citation).toEqual(
      identity.memory_citation
    )
    expect(FinalResponseIdentitySchema.safeParse({ ...identity, unknown: true }).success).toBe(
      false
    )
    expect(
      FinalResponseIdentitySchema.safeParse({
        ...identity,
        memory_citation: { ...identity.memory_citation, unknown: true },
      }).success
    ).toBe(false)
  })

  it('rejects unknown runtime fields at both event and nested model boundaries', () => {
    const event = {
      event: 'work_activity',
      run_id: 'run-strict',
      sequence: 1,
      item_id: 'work-strict',
      activity_key: 'web_search',
      status: 'started',
      details: {
        schema_version: 1,
        action: 'search',
        query: 'cash management rates',
        queries: [],
        sources: [],
      },
    }

    expect(RuntimeStreamEventSchema.safeParse({ ...event, unexpected: true }).success).toBe(false)
    expect(
      RuntimeStreamEventSchema.safeParse({
        ...event,
        details: { ...event.details, unexpected: true },
      }).success
    ).toBe(false)
  })

  it('normalizes contract strings while preserving streamed text whitespace', () => {
    const parsed = RuntimeStreamEventSchema.parse({
      event: 'assistant_message_delta',
      run_id: '  run-whitespace  ',
      sequence: 1,
      item_id: '  message-whitespace  ',
      phase: 'commentary',
      output_index: 0,
      delta: '  preserve this delta\n',
    })

    expect(parsed).toMatchObject({
      run_id: 'run-whitespace',
      item_id: 'message-whitespace',
      delta: '  preserve this delta\n',
    })
  })

  it('preserves whitespace inside arbitrary runtime JSON payloads', () => {
    const output = {
      stdout: { text: '  first line\nsecond line  ' },
      manifest: { replay_steps: [{ code: '\n  x = 1\n' }] },
      nested: [{ '  exact key  ': '\tindented\t' }],
    }
    const parsed = safeParseRuntimeStreamEvent({
      event: 'tool_result',
      run_id: 'run-json-whitespace',
      sequence: 1,
      call_id: 'call-json-whitespace',
      tool_name: 'analysis_exec',
      status: 'success',
      outcome: {
        schema_version: 2,
        kind: 'succeeded',
        execution_state: 'completed',
        side_effect_state: 'none',
        response_action: 'continue',
        error_code: null,
      },
      output,
      artifacts: [],
    })

    expect(parsed).toEqual(expect.objectContaining({ success: true }))
    if (parsed.success && parsed.data.event === 'tool_result') {
      expect(parsed.data.output).toEqual(output)
    }

    const permission = safeParseRuntimeStreamEvent({
      event: 'tool_permission_resolved',
      run_id: 'run-json-whitespace',
      sequence: 2,
      call_id: 'call-question-whitespace',
      tool_name: 'ask_user_question',
      decision: 'allow',
      answers: { '  question key  ': '  exact user response\n' },
    })
    expect(permission).toEqual(expect.objectContaining({ success: true }))
    if (permission.success && permission.data.event === 'tool_permission_resolved') {
      expect(permission.data.answers).toEqual({
        '  question key  ': '  exact user response\n',
      })
    }
  })

  it('rejects provenance spans whose end precedes their start', () => {
    expect(
      ProvenanceLocatorSchema.safeParse({
        start_char: 12,
        end_char: 11,
      }).success
    ).toBe(false)
  })

  it('hashes client-owned documents and empty graphs with canonical JSON', () => {
    const answer = createClientTextAnswer({
      text: 'Guide text',
      documentId: 'client-guide',
      runId: 'client-run',
      sessionId: 'client-session',
    })
    const { digest: documentDigest, ...documentPayload } = answer.document
    const { graph_hash: graphHash, ...graphPayload } = answer.attribution

    expect(documentDigest).toBe(digest(canonicalJsonString(documentPayload)))
    expect(graphHash).toBe(digest(canonicalJsonString(graphPayload)))
  })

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

  it('accepts the live CanonicalQuantity wire including semantic_role', () => {
    const quantity = {
      decimal_value: '83683.00',
      dimension: 'currency',
      canonical_unit: 'HKD',
      currency: 'HKD',
      semantic_role: 'observation',
    }

    expect(CanonicalQuantitySchema.safeParse(quantity)).toEqual(
      expect.objectContaining({ success: true })
    )
    expect(CanonicalQuantitySchema.parse(quantity).semantic_role).toBe('observation')
    expect(
      CanonicalQuantitySchema.parse({
        decimal_value: '83683.00',
        dimension: 'currency',
        canonical_unit: 'HKD',
        currency: 'HKD',
      }).semantic_role
    ).toBe('observation')
  })

  it('rejects an unknown quantity semantic_role', () => {
    expect(
      CanonicalQuantitySchema.safeParse({
        decimal_value: '83683.00',
        dimension: 'currency',
        canonical_unit: 'HKD',
        currency: 'HKD',
        semantic_role: 'threshold',
      }).success
    ).toBe(false)
  })

  it('accepts every canonical role published by the backend, including FX factors', () => {
    for (const role of openApiContract.components.schemas.CanonicalQuantity.properties.semantic_role
      .enum) {
      const quantity = CanonicalQuantitySchema.parse({
        decimal_value: '7.80',
        dimension: 'currency',
        canonical_unit: 'HKD',
        currency: 'HKD',
        per_unit: 'USD',
        semantic_role: role,
      })
      expect(quantity.semantic_role).toBe(role)
    }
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
      final_response_identity: {
        response_id: null,
        item_id: 'answer-hi',
        output_index: 0,
        provider_turn: 0,
        phase: 'final_answer',
      },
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
      final_response_identity: answerDocumentEvent.final_response_identity,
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
    expect(safeParseRuntimeStreamEvent(runCompletedEvent).data).toEqual(
      expect.objectContaining({
        final_response_identity: answerDocumentEvent.final_response_identity,
      })
    )
  })

  it('rejects a completed run without the canonical final response identity', () => {
    const parsed = RuntimeStreamEventSchema.safeParse({
      event: 'run_completed',
      run_id: 'run-missing-identity',
      sequence: 1,
      node: 'finalize',
      output: {},
    })

    expect(parsed.success).toBe(false)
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

  it('accepts explicitly provisional live assistant items', () => {
    expect(
      RuntimeStreamEventSchema.safeParse({
        event: 'assistant_message_started',
        run_id: 'run-typed',
        sequence: 1,
        node: 'model',
        item_id: 'answer-1',
        phase: null,
        output_index: 0,
      }).success
    ).toBe(true)
  })

  it.each(['completed', 'retracted'])(
    'requires a resolved phase unless an item is retracted: %s',
    (status) => {
      expect(
        RuntimeStreamEventSchema.safeParse({
          event: 'assistant_message',
          run_id: 'run-typed',
          sequence: 2,
          node: 'model',
          item_id: 'answer-1',
          phase: null,
          status,
          output_index: 0,
          text: 'Provisional prose',
        }).success
      ).toBe(status === 'retracted')
    }
  )

  it.each([null, 'commentary', 'final_answer'])(
    'retracts a private item with no text: %s',
    (phase) => {
      const result = safeParseRuntimeStreamEvent({
        event: 'assistant_message',
        run_id: 'run-private',
        sequence: 2,
        node: 'model',
        item_id: 'answer-private',
        phase,
        status: 'retracted',
        output_index: 0,
        text: '',
      })
      expect(result.success).toBe(true)
      if (result.success && result.data.event === 'assistant_message')
        expect(result.data.text).toBe('')
    }
  )

  it.each(['', ' \n\t'])('still rejects a completed item without visible text: %j', (text) => {
    expect(
      safeParseRuntimeStreamEvent({
        event: 'assistant_message',
        run_id: 'run-empty',
        sequence: 2,
        node: 'model',
        item_id: 'answer-empty',
        phase: 'final_answer',
        status: 'completed',
        output_index: 0,
        text,
      }).success
    ).toBe(false)
  })

  it('requires the canonical answer document to identify the final assistant item', () => {
    const answer = attributedAnswerFixture('Hi!', {
      runId: 'run-hi',
      sessionId: 'session-hi',
    })
    expect(
      RuntimeStreamEventSchema.safeParse({
        event: 'answer_document',
        run_id: 'run-hi',
        sequence: 1,
        node: 'finalize',
        document: answer.document,
        attribution: answer.attribution,
      }).success
    ).toBe(false)
  })
})
