import type { RuntimeStreamEvent } from '@/shared/api/streaming'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { describe, expect, it } from 'vitest'
import { createRuntimeEventProjectionState, projectRuntimeEvent } from '../runtimeEventProjector'

const runtimeEvent = (value: object): RuntimeStreamEvent => value as RuntimeStreamEvent

const toolDisplay = (state: 'running' | 'success', hidden = false) => ({
  schema_version: 2 as const,
  user_facing_name: 'Ledger read',
  group: 'ledger',
  capability_kind: 'read' as const,
  interaction_kind: 'none' as const,
  activity_surface: 'work' as const,
  result_surface: 'work' as const,
  collapse_kind: 'read' as const,
  result_kind: 'text' as const,
  transparent_wrapper: false,
  render_grouped: false,
  hidden,
  state,
  label: state === 'running' ? 'Reading ledger' : 'Ledger loaded',
})

describe('runtimeEventProjector', () => {
  it('starts a durable preparation row at admission and completes it in place', () => {
    const started = projectRuntimeEvent(
      runtimeEvent({
        event: 'run_started',
        run_id: 'run-work',
        sequence: 0,
        graph: 'vestry_langgraph',
        input: 'Analyze spending',
        metadata: {},
      }),
      createRuntimeEventProjectionState()
    )
    const completed = projectRuntimeEvent(
      runtimeEvent({
        event: 'work_activity',
        run_id: 'run-work',
        sequence: 1,
        item_id: 'work:run-work:preparing',
        activity_key: 'preparing',
        status: 'completed',
        duration_ms: 42,
        metadata: {},
        source: 'orchestrator',
      }),
      started.state
    )

    expect(started.effects).toContainEqual({
      type: 'run_timeline_item',
      item: {
        kind: 'work_activity',
        itemId: 'work:run-work:preparing',
        activityKey: 'preparing',
        status: 'started',
        durationMs: null,
        metadata: {},
      },
    })
    expect(completed.effects).toContainEqual({
      type: 'run_timeline_item',
      item: {
        kind: 'work_activity',
        itemId: 'work:run-work:preparing',
        activityKey: 'preparing',
        status: 'completed',
        durationMs: 42,
        metadata: {},
      },
    })

    const matching = projectRuntimeEvent(
      runtimeEvent({
        event: 'work_activity',
        run_id: 'run-work',
        sequence: 2,
        item_id: 'work:run-work:matching-capabilities',
        activity_key: 'matching_capabilities',
        status: 'completed',
        metadata: { match_count: 1 },
        source: 'orchestrator',
      }),
      completed.state
    )
    const legacySkillVisibility = projectRuntimeEvent(
      runtimeEvent({
        event: 'retrieval',
        run_id: 'run-work',
        sequence: 3,
        source: 'skill',
        query: 'Analyze spending',
        items: [
          {
            provenance: {
              provenance_id: 'skill:financial-modeling',
              source_kind: 'system',
              title: 'financial-modeling',
              metadata: {},
            },
          },
        ],
      }),
      matching.state
    )
    expect(legacySkillVisibility.effects).toEqual([])
  })

  it('projects commentary deltas into one stable item and lets the completed item win', () => {
    const events = [
      runtimeEvent({
        event: 'assistant_message_started',
        run_id: 'run-commentary',
        sequence: 1,
        item_id: 'commentary-1',
        phase: 'commentary',
        output_index: 0,
      }),
      runtimeEvent({
        event: 'assistant_message_delta',
        run_id: 'run-commentary',
        sequence: 2,
        item_id: 'commentary-1',
        phase: 'commentary',
        output_index: 0,
        delta: 'Checking ',
      }),
      runtimeEvent({
        event: 'assistant_message',
        run_id: 'run-commentary',
        sequence: 3,
        item_id: 'commentary-1',
        phase: 'commentary',
        output_index: 0,
        text: 'Checking the ledger.',
      }),
      runtimeEvent({
        event: 'assistant_message_delta',
        run_id: 'run-commentary',
        sequence: 4,
        item_id: 'commentary-1',
        phase: 'commentary',
        output_index: 0,
        delta: 'late',
      }),
    ]
    let state = createRuntimeEventProjectionState()
    const items: object[] = []
    for (const event of events) {
      const projection = projectRuntimeEvent(event, state)
      state = projection.state
      items.push(
        ...projection.effects
          .filter((effect) => effect.type === 'run_timeline_item')
          .map((effect) => effect.item)
      )
    }

    expect(items.at(-1)).toMatchObject({
      kind: 'commentary',
      itemId: 'commentary-1',
      text: 'Checking the ledger.',
      status: 'completed',
    })
    expect(state.assistantMessageItems['commentary-1']).toEqual({
      text: 'Checking the ledger.',
      status: 'completed',
    })
  })

  it('projects only current typed tool display semantics', () => {
    const visible = runtimeEvent({
      event: 'tool_call',
      run_id: 'run-tools',
      sequence: 1,
      call_id: 'call-visible',
      tool_name: 'ledger_read',
      arguments: {},
      display: toolDisplay('running'),
      execution_group: { id: 'parallel-1', mode: 'parallel', index: 0, size: 2 },
    })
    const hidden = runtimeEvent({
      ...visible,
      sequence: 2,
      call_id: 'call-hidden',
      display: toolDisplay('running', true),
    })

    const visibleProjection = projectRuntimeEvent(visible, createRuntimeEventProjectionState())
    expect(visibleProjection.effects).toMatchObject([
      {
        type: 'run_timeline_item',
        item: {
          kind: 'tool',
          callId: 'call-visible',
          display: { schema_version: 2, capability_kind: 'read' },
          executionGroup: { id: 'parallel-1', mode: 'parallel', index: 0, size: 2 },
        },
      },
    ])
    expect(projectRuntimeEvent(hidden, visibleProjection.state).effects).toEqual([])
  })

  it('projects permission and question lifecycles from semantic metadata', () => {
    const questionDisplay = {
      ...toolDisplay('running'),
      interaction_kind: 'question' as const,
      activity_surface: 'interaction' as const,
      result_surface: 'interaction' as const,
    }
    const request = runtimeEvent({
      event: 'tool_permission_request',
      run_id: 'run-question',
      sequence: 1,
      call_id: 'call-question',
      tool_name: 'ask_user_question',
      arguments: { questions: [{ question_id: 'account', question: 'Which account?' }] },
      display: questionDisplay,
    })
    const result = runtimeEvent({
      event: 'tool_result',
      run_id: 'run-question',
      sequence: 2,
      call_id: 'call-question',
      tool_name: 'ask_user_question',
      status: 'success',
      output: { answers_by_id: { account: 'Checking' } },
      artifacts: [],
      display: { ...questionDisplay, state: 'success' },
    })

    const first = projectRuntimeEvent(request, createRuntimeEventProjectionState())
    const second = projectRuntimeEvent(result, first.state)
    expect([...first.effects, ...second.effects]).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          type: 'run_timeline_item',
          item: expect.objectContaining({ kind: 'ask_question', callId: 'call-question' }),
        }),
        expect.objectContaining({
          type: 'tool_permission',
          permission: expect.objectContaining({
            status: 'allowed',
            arguments: { answers: { account: 'Checking' } },
          }),
        }),
      ])
    )
  })

  it('commits only the terminal document, attribution graph, artifacts, and run metadata', () => {
    const answer = attributedAnswerFixture('Runway is stable.', { runId: 'run-complete' })
    const artifact = {
      artifact_id: 'artifact-1',
      kind: 'json' as const,
      title: 'Result',
      mime_type: 'application/json',
      data: {},
      source_ids: [],
      metadata: {},
    }
    const answerEvent = runtimeEvent({
      event: 'answer_document',
      run_id: 'run-complete',
      sequence: 1,
      ...answer,
    })
    const completedEvent = runtimeEvent({
      event: 'run_completed',
      run_id: 'run-complete',
      sequence: 2,
      output: {
        ...answer,
        artifacts: [artifact],
        usage: {
          input_tokens: 10,
          cached_input_tokens: 2,
          output_tokens: 20,
          reasoning_tokens: 5,
        },
        duration_ms: 90,
        provider_model: 'model-1',
      },
    })

    const pending = projectRuntimeEvent(answerEvent, createRuntimeEventProjectionState())
    const completed = projectRuntimeEvent(completedEvent, pending.state)

    expect(completed.terminal).toBe('completed')
    expect(completed.effects).toContainEqual({
      type: 'assistant_done',
      interactionId: 'run-complete',
      document: answer.document,
      attribution: answer.attribution,
      artifacts: [artifact],
      proposalGroups: [],
      usage: {
        input_tokens: 10,
        cached_input_tokens: 2,
        output_tokens: 20,
        reasoning_tokens: 5,
      },
      durationMs: 90,
      providerModel: 'model-1',
    })
    expect(completed.state.hasCommittedAnswer).toBe(true)
  })

  it('rejects a terminal answer that differs from the streamed answer document', () => {
    const streamed = attributedAnswerFixture('First.', { runId: 'run-mismatch' })
    const terminal = attributedAnswerFixture('Second.', { runId: 'run-mismatch' })
    terminal.document.digest = 'b'.repeat(64)
    terminal.attribution.graph_hash = 'b'.repeat(64)
    const pending = projectRuntimeEvent(
      runtimeEvent({
        event: 'answer_document',
        run_id: 'run-mismatch',
        sequence: 1,
        ...streamed,
      }),
      createRuntimeEventProjectionState()
    )

    expect(() =>
      projectRuntimeEvent(
        runtimeEvent({
          event: 'run_completed',
          run_id: 'run-mismatch',
          sequence: 2,
          output: { ...terminal, artifacts: [] },
        }),
        pending.state
      )
    ).toThrow(/payloads differ/i)
  })

  it('projects verification counts and failures without manufacturing facts', () => {
    const projection = projectRuntimeEvent(
      runtimeEvent({
        event: 'verification',
        run_id: 'run-verify',
        sequence: 4,
        verifier: 'guardian',
        status: 'failed',
        summary: 'Graph could not be verified.',
        graph_hash: 'a'.repeat(64),
        issues: [],
        checked_claim_count: 3,
        checked_mention_count: 4,
        checked_formula_count: 1,
      }),
      createRuntimeEventProjectionState()
    )

    expect(projection.effects).toMatchObject([
      {
        type: 'run_timeline_item',
        item: {
          kind: 'verification',
          status: 'failed',
          step: {
            action: 'Verification failed after checking 4 evidence references',
            metadata: {
              checked_claim_count: 3,
              checked_mention_count: 4,
              checked_formula_count: 1,
              checked_citation_group_count: 0,
            },
          },
        },
      },
    ])
    expect(projection.state).not.toHaveProperty('collectedFacts')
    expect(projection.state).not.toHaveProperty('collectedSources')
  })

  it('projects terminal failures as ordered error items before the failure commit', () => {
    const projection = projectRuntimeEvent(
      runtimeEvent({
        event: 'run_failed',
        run_id: 'run-error',
        sequence: 4,
        error: { code: 'provider_error', message: 'Provider unavailable.', retryable: true },
      }),
      createRuntimeEventProjectionState()
    )

    expect(projection.effects).toMatchObject([
      { type: 'run_timeline_item', item: { kind: 'error', message: 'Provider unavailable.' } },
      { type: 'run_failed', errorMessage: 'Provider unavailable.' },
    ])
    expect(projection.terminal).toBe('failed')
  })

  it('dedupes durable reasoning copies after live-first window events', () => {
    const started = runtimeEvent({
      event: 'reasoning_window_started',
      run_id: 'run-thinking',
      sequence: 0,
      window_id: 'run-thinking:reasoning:0',
      provider_turn: 0,
      requested_effort: 'max',
      effective_effort: 'max',
    })
    const delta = runtimeEvent({
      event: 'reasoning_delta',
      run_id: 'run-thinking',
      sequence: 1,
      window_id: 'run-thinking:reasoning:0',
      provider_turn: 0,
      chunk_seq: 0,
      delta: 'raw thought',
      elapsed_ms: 125,
    })
    const completed = runtimeEvent({
      event: 'reasoning_window_completed',
      run_id: 'run-thinking',
      sequence: 2,
      window_id: 'run-thinking:reasoning:0',
      provider_turn: 0,
      provider_response_id: 'response-1',
      duration_ms: 250,
      reasoning_tokens: 4,
      finish_reason: 'stop',
      status: 'completed',
    })

    const liveStart = projectRuntimeEvent(started, createRuntimeEventProjectionState())
    const liveDelta = projectRuntimeEvent(delta, liveStart.state)
    const liveCompleted = projectRuntimeEvent(completed, liveDelta.state)
    expect(liveStart.effects).toMatchObject([
      {
        type: 'run_timeline_item',
        item: {
          kind: 'thinking',
          itemId: 'run-thinking:reasoning:0',
          text: '',
          status: 'streaming',
        },
      },
    ])
    expect(liveDelta.effects).toMatchObject([
      { type: 'run_timeline_item', item: { kind: 'thinking', text: 'raw thought' } },
    ])
    expect(liveCompleted.effects).toMatchObject([
      {
        type: 'run_timeline_item',
        item: { kind: 'thinking', status: 'completed', durationMs: 250 },
      },
    ])

    const durableStart = projectRuntimeEvent(started, liveCompleted.state, { globalSeq: 1 })
    const durableDelta = projectRuntimeEvent(delta, durableStart.state, { globalSeq: 2 })
    const durableCompleted = projectRuntimeEvent(completed, durableDelta.state, { globalSeq: 3 })
    expect(durableStart.effects).toEqual([])
    expect(durableDelta.effects).toEqual([])
    expect(durableCompleted.effects).toEqual([])
    expect(durableCompleted.state.maxSeenGlobalSeq).toBe(3)
  })

  it('seals an empty reasoning window so its shimmer cannot remain active', () => {
    const started = runtimeEvent({
      event: 'reasoning_window_started',
      run_id: 'run-empty-thinking',
      sequence: 0,
      window_id: 'run-empty-thinking:reasoning:0',
      provider_turn: 0,
      requested_effort: null,
      effective_effort: null,
    })
    const completed = runtimeEvent({
      event: 'reasoning_window_completed',
      run_id: 'run-empty-thinking',
      sequence: 1,
      window_id: 'run-empty-thinking:reasoning:0',
      provider_turn: 0,
      provider_response_id: 'response-empty',
      duration_ms: 80,
      reasoning_tokens: 0,
      finish_reason: 'tool_calls',
      status: 'completed',
    })

    const liveStart = projectRuntimeEvent(started, createRuntimeEventProjectionState())
    const liveCompleted = projectRuntimeEvent(completed, liveStart.state)

    expect(liveCompleted.effects).toMatchObject([
      {
        type: 'run_timeline_item',
        item: {
          kind: 'thinking',
          itemId: 'run-empty-thinking:reasoning:0',
          text: '',
          status: 'completed',
        },
      },
    ])
  })
})

describe('runtimeEventProjector globalSeq dedup', () => {
  const answer = attributedAnswerFixture('Hi', { runId: 'run-seq' })
  const answerDocument = runtimeEvent({
    event: 'answer_document',
    run_id: 'run-seq',
    sequence: 0,
    ...answer,
  })

  it('never deduplicates the cursor-free SSE path', () => {
    const first = projectRuntimeEvent(answerDocument, createRuntimeEventProjectionState())
    const second = projectRuntimeEvent(answerDocument, first.state)
    expect(first.effects).toHaveLength(2)
    expect(second.effects).toHaveLength(2)
    expect(second.state.maxSeenGlobalSeq).toBe(0)
  })

  it('deduplicates replayed WS cursors and advances for newer cursors', () => {
    const first = projectRuntimeEvent(answerDocument, createRuntimeEventProjectionState(), {
      globalSeq: 5,
    })
    expect(first.state.maxSeenGlobalSeq).toBe(5)
    expect(projectRuntimeEvent(answerDocument, first.state, { globalSeq: 5 }).effects).toEqual([])
    expect(projectRuntimeEvent(answerDocument, first.state, { globalSeq: 4 }).effects).toEqual([])
    expect(
      projectRuntimeEvent(answerDocument, first.state, { globalSeq: 6 }).state.maxSeenGlobalSeq
    ).toBe(6)
  })
})
