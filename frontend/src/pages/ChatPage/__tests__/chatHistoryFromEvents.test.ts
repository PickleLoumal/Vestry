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
import { describe, expect, it } from 'vitest'
import { buildChatHistoryFromEvents } from '../chatHistoryFromEvents'
import { deriveMarkdownFromParts } from '../chatStreamUtils'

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

const answerDelta = (runId: string, delta: string, sequence = 2): Record<string, unknown> => ({
  event: 'answer_delta',
  run_id: runId,
  sequence,
  node: 'synthesis',
  format: 'markdown',
  delta,
  visibility: 'user',
})

const runCompleted = (runId: string, text: string, sequence = 3): Record<string, unknown> => ({
  event: 'run_completed',
  run_id: runId,
  sequence,
  node: null,
  output: {
    answer: { format: 'markdown', text, visibility: 'user' },
    evidence: { records: [], provenance: [] },
    artifacts: [],
    usage: null,
    duration_ms: 90,
  },
})

const textOf = (message: { parts?: unknown; facts?: unknown }): string =>
  deriveMarkdownFromParts(
    message.parts as Parameters<typeof deriveMarkdownFromParts>[0],
    message.facts as Parameters<typeof deriveMarkdownFromParts>[1]
  )

describe('buildChatHistoryFromEvents', () => {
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
        envelope(1, runStarted('run-m', { input: 'Spending on @Checking?', metadata: { mentions: [mention] } })),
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
