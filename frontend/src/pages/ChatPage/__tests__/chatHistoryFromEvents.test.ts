/**
 * Characterization tests for `buildChatHistoryFromEvents` (VES-168
 * b-build-from-events). These lock the CURRENT folder behavior: the pure
 * `{globalSeq, event}[]` → `{messages, nextMessageId, inflightRun}` rebuild
 * used by the resident transcript store for active-chain replay.
 *
 * Fixtures use the REAL `RuntimeStreamEvent` shapes (cast through a helper the
 * same way `runtimeEventProjector.test.ts` casts its JSON). The folder consumes
 * typed events without re-validating through Zod, so optional/defaulted fields
 * may be omitted.
 */

import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { describe, expect, it } from 'vitest'
import { buildChatHistoryFromEvents } from '../chatHistoryFromEvents'

const event = (raw: Record<string, unknown>): RuntimeStreamEvent =>
  raw as unknown as RuntimeStreamEvent

const envelope = (globalSeq: number, raw: Record<string, unknown>): RuntimeEnvelope => ({
  globalSeq,
  event: event(raw),
})

const runStarted = (
  runId: string,
  options: { input?: string; metadata?: Record<string, unknown>; sequence?: number } = {}
): Record<string, unknown> => ({
  event: 'run_started',
  run_id: runId,
  sequence: options.sequence ?? 0,
  node: 'bootstrap',
  graph: 'vestry',
  ...(options.input !== undefined ? { input: options.input } : {}),
  thread_id: 'thread-1',
  metadata: options.metadata ?? {},
})

const reasoningDelta = (
  runId: string,
  delta: string,
  elapsedMs: number,
  sequence = 1
): Record<string, unknown> => ({
  event: 'reasoning_delta',
  run_id: runId,
  sequence,
  node: 'synthesis',
  delta,
  elapsed_ms: elapsedMs,
})

const attributedFor = (runId: string, text: string) => {
  const answer = attributedAnswerFixture(text)
  answer.document.document_id = `doc_${runId}`
  answer.attribution.document_id = `doc_${runId}`
  answer.attribution.graph_id = `graph_${runId}`
  answer.attribution.run_id = runId
  return answer
}

const answerDelta = (runId: string, delta: string, sequence = 2): Record<string, unknown> => ({
  event: 'answer_document',
  run_id: runId,
  sequence,
  node: 'finalize',
  ...attributedFor(runId, delta),
})

const assistantMessage = (
  runId: string,
  itemId: string,
  text: string,
  sequence: number
): Record<string, unknown> => ({
  event: 'assistant_message',
  run_id: runId,
  sequence,
  node: 'synthesis',
  item_id: itemId,
  phase: 'commentary',
  text,
})

const assistantMessageStarted = (
  runId: string,
  itemId: string,
  sequence: number
): Record<string, unknown> => ({
  event: 'assistant_message_started',
  run_id: runId,
  sequence,
  node: 'synthesis',
  item_id: itemId,
  phase: 'commentary',
  output_index: 0,
})

const assistantMessageDelta = (
  runId: string,
  itemId: string,
  delta: string,
  sequence: number
): Record<string, unknown> => ({
  event: 'assistant_message_delta',
  run_id: runId,
  sequence,
  node: 'synthesis',
  item_id: itemId,
  phase: 'commentary',
  output_index: 0,
  delta,
})

const toolCall = (runId: string, callId: string, sequence: number): Record<string, unknown> => ({
  event: 'tool_call',
  run_id: runId,
  sequence,
  node: 'tool_execution',
  call_id: callId,
  tool_name: 'ledger_read',
  arguments: {},
})

const toolResult = (runId: string, callId: string, sequence: number): Record<string, unknown> => ({
  event: 'tool_result',
  run_id: runId,
  sequence,
  node: 'tool_execution',
  call_id: callId,
  tool_name: 'ledger_read',
  status: 'success',
  summary: 'Ledger loaded.',
  output: {},
  provenance: [],
  evidence: [],
  artifacts: [],
  duration_ms: 10,
})

const questionDisplay = (state: 'ask' | 'allow' | 'success'): Record<string, unknown> => ({
  schema_version: 2,
  user_facing_name: 'Questions',
  group: 'chat',
  collapse_kind: 'default',
  result_kind: 'approval',
  transparent_wrapper: false,
  render_grouped: false,
  hidden: false,
  state,
  capability_kind: 'action',
  interaction_kind: 'question',
  activity_surface: 'interaction',
  result_surface: 'interaction',
})

const verification = (runId: string, sequence: number): Record<string, unknown> => ({
  event: 'verification',
  run_id: runId,
  sequence,
  node: 'verification',
  verifier: 'guardian',
  status: 'passed',
  summary: 'Claims verified.',
  provenance: [],
  evidence: [],
  claims: [],
  issues: [],
})

const runCompleted = (runId: string, text: string, sequence = 3): Record<string, unknown> => ({
  event: 'run_completed',
  run_id: runId,
  sequence,
  node: null,
  output: {
    ...attributedFor(runId, text),
    artifacts: [],
    usage: null,
    duration_ms: 90,
  },
})

const textOf = (message: { content?: unknown }): string =>
  typeof message.content === 'string' ? message.content : ''

describe('buildChatHistoryFromEvents', () => {
  it('keeps streamed commentary at its started position and lets completed text win', () => {
    const runId = 'run-commentary-lifecycle'
    const result = buildChatHistoryFromEvents(
      [
        envelope(1, runStarted(runId, { input: 'Inspect my ledger' })),
        envelope(2, assistantMessageStarted(runId, 'commentary-1', 1)),
        envelope(3, toolCall(runId, 'call-1', 2)),
        envelope(4, assistantMessageDelta(runId, 'commentary-1', 'I’ll inspect ', 3)),
        envelope(5, assistantMessageDelta(runId, 'commentary-1', 'the ledger.', 4)),
        envelope(6, assistantMessage(runId, 'commentary-1', 'I’ll inspect the ledger first.', 5)),
        envelope(7, toolResult(runId, 'call-1', 6)),
        envelope(8, answerDelta(runId, 'Verified answer.', 7)),
        envelope(9, runCompleted(runId, 'Verified answer.', 8)),
      ],
      1
    )

    expect(result.messages[1]?.runTimeline).toMatchObject([
      { kind: 'work_activity', activityKey: 'preparing' },
      {
        kind: 'commentary',
        itemId: 'commentary-1',
        text: 'I’ll inspect the ledger first.',
        status: 'completed',
      },
      { kind: 'tool', callId: 'call-1' },
      { kind: 'final_answer', itemId: `answer:${runId}`, status: 'completed' },
    ])
  })

  it('returns an empty transcript for an empty envelope window', () => {
    const result = buildChatHistoryFromEvents([], 42)
    expect(result).toEqual({ messages: [], nextMessageId: 42, inflightRun: null })
  })

  it('folds a single completed run into a user + finalized strategist pair', () => {
    const result = buildChatHistoryFromEvents(
      [
        envelope(1, runStarted('run-1', { input: 'How is runway?' })),
        envelope(2, reasoningDelta('run-1', 'Checking the ledger.', 120)),
        envelope(3, answerDelta('run-1', 'Runway is healthy.')),
        envelope(4, runCompleted('run-1', 'Runway is healthy.')),
      ],
      1
    )

    expect(result.messages).toHaveLength(2)
    expect(result.messages[0]).toMatchObject({
      id: 1,
      role: 'user',
      content: 'How is runway?',
    })
    const strategist = result.messages[1]
    expect(strategist.id).toBe(2)
    expect(strategist.role).toBe('strategist')
    expect(strategist.isLoading).toBe(false)
    expect(strategist.content).toBe('Runway is healthy.')
    // Completed turn carries the run id onto both rows.
    expect(strategist.interactionId).toBe('run-1')
    expect(result.inflightRun).toBeNull()
    expect(result.nextMessageId).toBe(3)
  })

  it('rebuilds commentary and completed tool rows in their original event order', () => {
    const result = buildChatHistoryFromEvents(
      [
        envelope(1, runStarted('run-timeline', { input: 'Check the ledger' })),
        envelope(2, assistantMessage('run-timeline', 'message-1', 'I’ll inspect the ledger.', 1)),
        envelope(3, toolCall('run-timeline', 'call-1', 2)),
        envelope(4, toolResult('run-timeline', 'call-1', 3)),
        envelope(5, assistantMessage('run-timeline', 'message-2', 'The ledger is consistent.', 4)),
        envelope(6, verification('run-timeline', 5)),
        envelope(7, answerDelta('run-timeline', 'Final answer.', 6)),
        envelope(8, runCompleted('run-timeline', 'Final answer.', 7)),
      ],
      1
    )

    expect(result.messages[1]?.runTimeline).toMatchObject([
      { kind: 'work_activity', activityKey: 'preparing' },
      { kind: 'commentary', itemId: 'message-1', text: 'I’ll inspect the ledger.' },
      {
        kind: 'tool',
        callId: 'call-1',
        toolName: 'ledger_read',
        step: { action: 'Completed ledger_read' },
      },
      { kind: 'commentary', itemId: 'message-2', text: 'The ledger is consistent.' },
      {
        kind: 'verification',
        itemId: 'run-timeline:5',
        step: { action: 'Verification passed' },
      },
      {
        kind: 'final_answer',
        itemId: 'answer:run-timeline',
        text: 'Final answer.',
        status: 'completed',
      },
    ])
    expect(result.messages[1]?.thinkingSteps).toEqual(
      expect.not.arrayContaining([
        expect.objectContaining({ action: 'Calling ledger_read' }),
        expect.objectContaining({ action: 'Completed ledger_read' }),
        expect.objectContaining({ action: 'Verification passed' }),
      ])
    )
  })

  it('replays interactive cards, artifacts, verification, and the final answer in one order', () => {
    const runId = 'run-complete-transcript'
    const result = buildChatHistoryFromEvents(
      [
        envelope(1, runStarted(runId, { input: 'Prepare and verify this transaction' })),
        envelope(2, assistantMessage(runId, 'commentary-1', 'I’ll prepare the change.', 1)),
        envelope(3, {
          event: 'tool_permission_request',
          run_id: runId,
          sequence: 2,
          call_id: 'call-question',
          tool_name: 'clarify_user',
          display: questionDisplay('ask'),
          arguments: {
            request_id: 'request-account',
            questions: [
              {
                question_id: 'question-account',
                header: 'Account',
                question: 'Which account?',
                multiSelect: false,
                options: [
                  { label: 'Checking', description: 'Primary account' },
                  { label: 'Savings', description: 'Reserve account' },
                ],
              },
            ],
          },
        }),
        envelope(4, {
          event: 'tool_permission_resolved',
          run_id: runId,
          sequence: 3,
          call_id: 'call-question',
          tool_name: 'clarify_user',
          decision: 'allow',
          display: questionDisplay('allow'),
        }),
        envelope(5, {
          event: 'tool_result',
          run_id: runId,
          sequence: 4,
          call_id: 'call-question',
          tool_name: 'clarify_user',
          status: 'success',
          summary: 'Captured answer.',
          display: questionDisplay('success'),
          output: {
            answers: { 'Which account?': 'Savings' },
            answers_by_id: { 'question-account': 'Checking' },
          },
          provenance: [],
          evidence: [],
          artifacts: [],
          duration_ms: 5,
        }),
        envelope(6, {
          event: 'tool_result',
          run_id: runId,
          sequence: 5,
          call_id: 'call-proposal',
          tool_name: 'propose_transaction',
          status: 'success',
          summary: 'Prepared proposal.',
          output: {
            proposal_group: {
              group_id: 'group-1',
              kind: 'transaction_batch',
              status: 'pending',
              title: 'Transaction proposal',
              summary: 'One transaction.',
              version: 1,
              items: [
                {
                  item_id: 'item-1',
                  display_order: 1,
                  action_type: 'create_transaction',
                  status: 'pending',
                  current_revision: {
                    revision_id: 'revision-1',
                    summary: 'Create transaction',
                    details: {},
                    impact_snapshot: {},
                    payload: { amount: 42 },
                    status: 'pending',
                  },
                },
              ],
            },
          },
          provenance: [],
          evidence: [],
          artifacts: [
            {
              artifact_id: 'artifact-1',
              kind: 'table',
              title: 'Transaction preview',
              mime_type: 'application/json',
              data: { columns: [], rows: [] },
              provenance_ids: [],
              metadata: {},
            },
          ],
          duration_ms: 10,
        }),
        envelope(7, verification(runId, 6)),
        envelope(8, answerDelta(runId, 'Verified answer.', 7)),
        envelope(9, runCompleted(runId, 'Verified answer.', 8)),
      ],
      1
    )

    const timeline = result.messages[1]?.runTimeline ?? []
    expect(timeline.map((item) => item.kind)).toEqual([
      'work_activity',
      'commentary',
      'ask_question',
      'tool',
      'proposal',
      'verification',
      'final_answer',
    ])
    expect(timeline).toMatchObject([
      { kind: 'work_activity', activityKey: 'preparing' },
      { kind: 'commentary', itemId: 'commentary-1' },
      {
        kind: 'ask_question',
        callId: 'call-question',
        permission: {
          status: 'allowed',
          arguments: {
            request_id: 'request-account',
            questions: [
              expect.objectContaining({
                question_id: 'question-account',
                question: 'Which account?',
              }),
            ],
            answers: { 'question-account': 'Checking' },
          },
        },
      },
      { kind: 'tool', callId: 'call-proposal' },
      { kind: 'proposal', groupId: 'group-1' },
      { kind: 'verification', itemId: `${runId}:6`, status: 'passed' },
      { kind: 'final_answer', itemId: `answer:${runId}`, status: 'completed' },
    ])
    expect(timeline).not.toContainEqual(expect.objectContaining({ kind: 'artifact' }))
    expect(result.messages[1]?.artifacts).toMatchObject([{ artifact_id: 'artifact-1' }])
    expect(
      timeline.find((item) => item.kind === 'ask_question')?.permission.arguments
    ).toMatchObject({ answers: { 'question-account': 'Checking' } })
  })

  it('keeps a detached permission continuation with a repeated run_started on one row', () => {
    const result = buildChatHistoryFromEvents(
      [
        envelope(1, runStarted('run-resumed', { input: 'Save this memory' })),
        envelope(2, assistantMessage('run-resumed', 'message-1', "I'll save that memory.", 1)),
        envelope(3, toolCall('run-resumed', 'call-1', 2)),
        envelope(4, toolResult('run-resumed', 'call-1', 3)),
        // LangGraph bootstrap runs again when a persisted permission is resumed.
        envelope(5, runStarted('run-resumed', { input: 'Save this memory', sequence: 4 })),
        envelope(6, answerDelta('run-resumed', 'Memory saved.', 5)),
        envelope(7, runCompleted('run-resumed', 'Memory saved.', 6)),
      ],
      1
    )

    expect(result.messages).toHaveLength(2)
    expect(result.messages.map((message) => message.role)).toEqual(['user', 'strategist'])
    expect(result.messages[1]).toMatchObject({
      interactionId: 'run-resumed',
      content: 'Memory saved.',
      runTimeline: [
        { kind: 'work_activity', activityKey: 'preparing' },
        { kind: 'commentary', itemId: 'message-1' },
        { kind: 'tool', callId: 'call-1' },
        { kind: 'final_answer', itemId: 'answer:run-resumed', status: 'completed' },
      ],
    })
  })

  it('keeps the final run loading and returns its projection cursor when no terminal arrived', () => {
    const result = buildChatHistoryFromEvents(
      [
        envelope(5, runStarted('run-inflight', { input: 'Tell me more' })),
        envelope(6, reasoningDelta('run-inflight', 'Still thinking.', 300)),
        envelope(7, answerDelta('run-inflight', 'Partial answer')),
      ],
      1
    )

    expect(result.messages).toHaveLength(2)
    const strategist = result.messages[1]
    expect(strategist.id).toBe(2)
    expect(strategist.role).toBe('strategist')
    expect(strategist.isLoading).toBe(true)
    expect(textOf(strategist)).toBe('Partial answer')

    expect(result.inflightRun).not.toBeNull()
    expect(result.inflightRun).toMatchObject({
      runId: 'run-inflight',
      loadingMessageId: 2,
      userMessageId: 1,
      maxSeenGlobalSeq: 7,
    })
    expect(typeof result.inflightRun?.thinkingStartTime).toBe('number')
    // Projection state is carried forward with the same global-seq floor so the
    // live tail can resume idempotently.
    expect(result.inflightRun?.projection.maxSeenGlobalSeq).toBe(7)

    // The user row is back-filled with the run id while the turn is in-flight.
    expect(result.messages[0]).toMatchObject({ role: 'user', interactionId: 'run-inflight' })
  })

  it('emits only a loading row when run_started carries no input', () => {
    const result = buildChatHistoryFromEvents(
      [
        envelope(1, runStarted('run-noinput')),
        envelope(2, runCompleted('run-noinput', 'Answer without a prompt')),
      ],
      1
    )

    expect(result.messages).toHaveLength(1)
    expect(result.messages[0].role).toBe('strategist')
    expect(result.messages.some((message) => message.role === 'user')).toBe(false)
    // Both ids are still allocated even though the user row is skipped.
    expect(result.nextMessageId).toBe(3)
  })

  it('propagates run_started metadata.mentions onto the user message', () => {
    const mention = {
      type: 'account',
      id: 'acc-1',
      label_snapshot: 'Checking',
      account_type: 'depository',
      subtype: 'checking',
      currency_code: 'USD',
    }
    const result = buildChatHistoryFromEvents(
      [
        envelope(
          1,
          runStarted('run-m', {
            input: 'Spending on @Checking?',
            metadata: { mentions: [mention] },
          })
        ),
        envelope(2, runCompleted('run-m', 'Reviewed.')),
      ],
      1
    )

    expect(result.messages[0]).toMatchObject({ role: 'user' })
    expect(result.messages[0].mentions).toEqual([mention])
  })

  it('folds two completed runs into ordered user/strategist pairs', () => {
    const result = buildChatHistoryFromEvents(
      [
        envelope(1, runStarted('run-1', { input: 'Q1' })),
        envelope(2, answerDelta('run-1', 'A1')),
        envelope(3, runCompleted('run-1', 'A1')),
        envelope(4, runStarted('run-2', { input: 'Q2' })),
        envelope(5, answerDelta('run-2', 'A2')),
        envelope(6, runCompleted('run-2', 'A2')),
      ],
      1
    )

    expect(result.messages).toHaveLength(4)
    expect(result.messages.map((message) => message.role)).toEqual([
      'user',
      'strategist',
      'user',
      'strategist',
    ])
    expect(result.messages[0].content).toBe('Q1')
    expect(result.messages[1].content).toBe('A1')
    expect(result.messages[2].content).toBe('Q2')
    expect(result.messages[3].content).toBe('A2')
    expect(result.nextMessageId).toBe(5)
    expect(result.inflightRun).toBeNull()
  })

  it('opens a synthetic group for an event with no preceding run_started so its content survives', () => {
    const result = buildChatHistoryFromEvents(
      [envelope(1, answerDelta('orphan-run', 'Orphaned content'))],
      1
    )

    expect(result.messages).toHaveLength(1)
    const strategist = result.messages[0]
    expect(strategist.role).toBe('strategist')
    expect(textOf(strategist)).toBe('Orphaned content')
    expect(result.inflightRun).toMatchObject({ runId: 'orphan-run' })
  })
})
