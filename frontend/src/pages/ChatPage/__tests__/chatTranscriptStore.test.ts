/**
 * Characterization tests for the resident `ChatTranscriptStore` (VES-168
 * b-provider-store). These lock the CURRENT store contract: external-store
 * subscribe/getSnapshot, optimistic turn lifecycle, live WS ingest with
 * global-seq dedup, active-chain replay (events vs legacy), session-state
 * hydration, LRU eviction, and Stop/cancel.
 *
 * Everything uses the REAL collaborators (`chatPageReducer`, `runtimeEventProjector`,
 * `chatStreamUtils`, `buildChatHistoryFromEvents`) — nothing is mocked. Event
 * fixtures are cast through a helper exactly like `runtimeEventProjector.test.ts`.
 */

import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { chatPageActions } from '../chatPageReducer'
import { buildLoadingMessage, buildUserMessage } from '../chatStreamUtils'
import { ChatTranscriptStore, EMPTY_SESSION_SNAPSHOT } from '../chatTranscriptStore'
import type { ChatMention } from '../mentions/types'
import type { ChatMessage } from '../types'

const event = (raw: Record<string, unknown>): RuntimeStreamEvent =>
  raw as unknown as RuntimeStreamEvent

const envelope = (globalSeq: number, raw: Record<string, unknown>): RuntimeEnvelope => ({
  globalSeq,
  event: event(raw),
})

const runStarted = (
  runId: string,
  options: { input?: string; sequence?: number; metadata?: Record<string, unknown> } = {}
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

const answerPreview = (runId: string, delta: string, sequence = 1): RuntimeStreamEvent =>
  event({
    event: 'answer_preview_delta',
    run_id: runId,
    sequence,
    node: 'synthesis',
    delta,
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

const runFailed = (runId: string, sequence = 3): Record<string, unknown> => ({
  event: 'run_failed',
  run_id: runId,
  sequence,
  node: 'synthesis',
  error: { code: 'provider_unavailable', message: 'Provider unavailable', retryable: true },
})

const strategistRow = (messages: ChatMessage[]): ChatMessage | undefined =>
  messages.find((message) => message.role === 'strategist')

const textOf = (message: ChatMessage | undefined): string =>
  message?.document?.plain_text ?? message?.content ?? ''

const validProposalGroup = () => ({
  group_id: 'pg-1',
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
        revision_id: 'rev-1',
        summary: 'Create transaction',
        details: {},
        impact_snapshot: {},
        payload: { amount: 88.2 },
        status: 'pending',
      },
    },
  ],
})

let store: ChatTranscriptStore

beforeEach(() => {
  store = new ChatTranscriptStore()
})

describe('ChatTranscriptStore — external-store contract', () => {
  it('returns the shared EMPTY_SESSION_SNAPSHOT for an unknown session', () => {
    expect(store.getSnapshot('never-seen')).toBe(EMPTY_SESSION_SNAPSHOT)
  })

  it('notifies subscribers on a mutating op and stops after unsubscribe', () => {
    const listener = vi.fn()
    const unsubscribe = store.subscribe(listener)

    store.beginReplay('sess-1')
    expect(listener).toHaveBeenCalledTimes(1)

    unsubscribe()
    store.beginReplay('sess-1')
    expect(listener).toHaveBeenCalledTimes(1)
  })
})

describe('ChatTranscriptStore — startLocalTurn', () => {
  it('appends user + loading rows, flags processing, and exposes the active run', () => {
    const mentions: ChatMention[] = [
      {
        type: 'account',
        id: 'acc-1',
        label_snapshot: 'Cash',
        account_type: null,
        currency_code: null,
      },
    ]

    const ids = store.startLocalTurn('sess-1', {
      requestId: 'req-1',
      query: 'How is my runway?',
      mentions,
    })

    expect(ids).toEqual({ userMessageId: 1, loadingMessageId: 2 })

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot.isProcessing).toBe(true)
    expect(snapshot.messages).toHaveLength(2)
    expect(snapshot.messages[0]).toMatchObject({
      id: 1,
      role: 'user',
      content: 'How is my runway?',
      mentions,
    })
    expect(snapshot.messages[1]).toMatchObject({ id: 2, role: 'strategist', isLoading: true })

    expect(store.peekActiveRun('sess-1')).toMatchObject({
      runId: null,
      requestId: 'req-1',
      loadingMessageId: 2,
      userMessageId: 1,
      hasStartedThinking: false,
      submittedPrompt: 'How is my runway?',
      submittedMentions: mentions,
    })
  })

  it('allocates monotonic message ids', () => {
    store.startLocalTurn('sess-1', { requestId: 'req-1', query: 'Q' })
    expect(store.allocateMessageId('sess-1')).toBe(3)
    expect(store.allocateMessageId('sess-1')).toBe(4)
  })
})

describe('ChatTranscriptStore — live ingest', () => {
  it('advances the rendered attention cursor only for user-attention events', () => {
    store.startLocalTurn('sess-1', { requestId: 'req-1', query: 'Prompt' })

    store.ingestEnvelope('sess-1', envelope(41, runStarted('run-attention', { input: 'Prompt' })))
    store.ingestEnvelope('sess-1', envelope(42, answerDelta('run-attention', 'Answer')))
    expect(store.getSnapshot('sess-1').latestAttentionGlobalSeq).toBe(0)

    store.ingestEnvelope('sess-1', envelope(43, runCompleted('run-attention', 'Answer')))
    expect(store.getSnapshot('sess-1').latestAttentionGlobalSeq).toBe(43)
  })

  it('binds run_started, accepts the typed answer document, and finalizes on run_completed', () => {
    store.startLocalTurn('sess-1', { requestId: 'req-1', query: 'Prompt' })

    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-live', { input: 'Prompt' })))
    expect(store.getSnapshot('sess-1').activeRunId).toBe('run-live')
    expect(store.peekActiveRun('sess-1')?.runId).toBe('run-live')

    store.ingestEnvelope('sess-1', envelope(2, answerDelta('run-live', 'Hello world')))
    let snapshot = store.getSnapshot('sess-1')
    expect(snapshot.isProcessing).toBe(true)
    expect(textOf(strategistRow(snapshot.messages))).toBe('Hello world')
    expect(strategistRow(snapshot.messages)?.isLoading).toBe(true)

    store.ingestEnvelope('sess-1', envelope(3, runCompleted('run-live', 'Hello world')))
    snapshot = store.getSnapshot('sess-1')
    expect(snapshot.isProcessing).toBe(false)
    expect(snapshot.activeRunId).toBeNull()
    expect(snapshot.lastRunOutcome).toBe('completed')
    const strategist = strategistRow(snapshot.messages)
    expect(strategist?.isLoading).toBe(false)
    expect(strategist?.content).toBe('Hello world')
    expect(store.peekActiveRun('sess-1')).toBeNull()
  })

  it('renders transient answer text in place and replaces it with the canonical document', () => {
    vi.useFakeTimers()
    try {
      store.startLocalTurn('sess-1', { requestId: 'req-preview', query: 'Prompt' })
      store.ingestEnvelope('sess-1', envelope(1, runStarted('run-preview', { input: 'Prompt' })))

      store.ingestTransientEvent('sess-1', answerPreview('run-preview', 'Hel'))
      store.ingestTransientEvent('sess-1', answerPreview('run-preview', 'lo', 2))

      let strategist = strategistRow(store.getSnapshot('sess-1').messages)
      expect(strategist?.answerPreview).toBe('Hel')
      expect(strategist?.document).toBeNull()

      store.ingestTransientEvent(
        'sess-1',
        event({
          event: 'answer_preview_retract',
          run_id: 'run-preview',
          sequence: 3,
          node: 'synthesis',
          chars: 2,
        })
      )
      strategist = strategistRow(store.getSnapshot('sess-1').messages)
      expect(strategist?.answerPreview).toBe('Hel')

      store.ingestTransientEvent(
        'sess-1',
        event({
          event: 'answer_preview_reset',
          run_id: 'run-preview',
          sequence: 4,
          node: 'synthesis',
        })
      )
      vi.advanceTimersByTime(40)
      strategist = strategistRow(store.getSnapshot('sess-1').messages)
      expect(strategist?.answerPreview).toBeUndefined()

      store.ingestEnvelope('sess-1', envelope(2, answerDelta('run-preview', 'Canonical answer')))
      strategist = strategistRow(store.getSnapshot('sess-1').messages)
      expect(strategist?.answerPreview).toBeUndefined()
      expect(strategist?.document?.plain_text).toBe('Canonical answer')
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows the first preview delta immediately and batches later deltas for at most 40ms', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(1_000))
    try {
      store.startLocalTurn('sess-1', { requestId: 'req-preview', query: 'Prompt' })
      store.ingestEnvelope('sess-1', envelope(1, runStarted('run-preview', { input: 'Prompt' })))

      store.ingestTransientEvent('sess-1', answerPreview('run-preview', 'Hello'))
      expect(strategistRow(store.getSnapshot('sess-1').messages)?.answerPreview).toBe('Hello')

      store.ingestTransientEvent('sess-1', answerPreview('run-preview', ' ', 2))
      store.ingestTransientEvent('sess-1', answerPreview('run-preview', 'world', 3))
      expect(strategistRow(store.getSnapshot('sess-1').messages)?.answerPreview).toBe('Hello')

      vi.advanceTimersByTime(39)
      expect(strategistRow(store.getSnapshot('sess-1').messages)?.answerPreview).toBe('Hello')

      vi.advanceTimersByTime(1)
      expect(strategistRow(store.getSnapshot('sess-1').messages)?.answerPreview).toBe('Hello world')
    } finally {
      vi.useRealTimers()
    }
  })

  it('records a failed terminal outcome separately from completion', () => {
    store.startLocalTurn('sess-1', { requestId: 'req-1', query: 'Prompt' })
    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-failed', { input: 'Prompt' })))

    store.ingestEnvelope('sess-1', envelope(2, runFailed('run-failed')))

    expect(store.getSnapshot('sess-1')).toMatchObject({
      isProcessing: false,
      lastRunOutcome: 'failed',
    })
  })

  it('commits a visible terminal error and quarantines a run after a protocol violation', () => {
    store.startLocalTurn('sess-1', { requestId: 'req-1', query: 'Prompt' })
    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-corrupt', { input: 'Prompt' })))
    store.ingestTransientEvent('sess-1', answerPreview('run-corrupt', 'draft'))
    store.ingestTransientEvent('sess-1', answerPreview('run-corrupt', ' tail', 2))

    store.reportProtocolViolation('sess-1', 'run-corrupt', 'Invalid runtime event contract')
    store.ingestEnvelope('sess-1', envelope(2, runCompleted('run-corrupt', 'Must not render')))

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot).toMatchObject({ isProcessing: false, lastRunOutcome: 'failed' })
    expect(strategistRow(snapshot.messages)).toMatchObject({
      content: 'Error: Protocol violation: Invalid runtime event contract',
      isLoading: false,
      sseComplete: true,
      document: null,
      attribution: null,
      answerPreview: undefined,
    })
  })

  it('projects a persisted terminal answer even when local run state was lost', () => {
    store.setActiveSession('sess-1')
    store.ingestEnvelope('sess-1', envelope(9, runCompleted('run-recovered', 'Recovered answer')))

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot).toMatchObject({
      isProcessing: false,
      activeRunId: null,
      lastRunOutcome: 'completed',
    })
    expect(snapshot.messages).toHaveLength(1)
    expect(strategistRow(snapshot.messages)).toMatchObject({
      role: 'strategist',
      content: 'Recovered answer',
      isLoading: false,
    })
  })

  it('applies a duplicate globalSeq envelope only once (replay→live dedup)', () => {
    store.startLocalTurn('sess-1', { requestId: 'req-1', query: 'Prompt' })
    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-dup', { input: 'Prompt' })))

    const duplicate = envelope(2, answerDelta('run-dup', 'X'))
    store.ingestEnvelope('sess-1', duplicate)
    store.ingestEnvelope('sess-1', duplicate)

    const strategist = strategistRow(store.getSnapshot('sess-1').messages)
    expect(strategist?.document?.plain_text).toBe('X')
    expect(textOf(strategist)).toBe('X')
  })

  it('starts a remote turn (no matching local run) and builds fresh user + loading rows', () => {
    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-fresh', { input: 'Remote prompt' })))

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot.activeRunId).toBe('run-fresh')
    expect(snapshot.isProcessing).toBe(true)
    expect(snapshot.messages).toHaveLength(2)
    expect(snapshot.messages[0]).toMatchObject({ role: 'user', content: 'Remote prompt' })
    expect(snapshot.messages[1]).toMatchObject({ role: 'strategist', isLoading: true })
  })

  it('preserves run_started mention metadata when building a remote user row', () => {
    const mentions: ChatMention[] = [
      {
        type: 'account',
        id: 'acc-pluse',
        label_snapshot: 'Pluse HKD',
        account_type: 'credit_card',
        currency_code: 'HKD',
        card_network: 'unionpay',
        card_last4: '1785',
      },
    ]

    store.ingestEnvelope(
      'sess-1',
      envelope(
        1,
        runStarted('run-mentions', {
          input: '@Pluse HKD installment',
          metadata: { mentions },
        })
      )
    )

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot.messages[0]).toMatchObject({
      role: 'user',
      content: '@Pluse HKD installment',
      mentions,
    })
  })

  it('adopts a matching optimistic tail instead of duplicating user + loading rows', () => {
    // Seed an orphaned optimistic tail (a just-sent turn whose activeRun was
    // dropped): a user bubble + a trailing loading strategist row, with no
    // active run bound. `ensure` via `setActiveSession` keeps the runtime so a
    // later ingest does not reset the transcript.
    store.setActiveSession('sess-1')
    store.dispatch('sess-1', chatPageActions.appendUserMessage(buildUserMessage(1, 'Adopt me')))
    store.dispatch(
      'sess-1',
      chatPageActions.appendLoadingMessage(buildLoadingMessage(2, Date.now()))
    )

    store.ingestEnvelope('sess-1', envelope(5, runStarted('run-adopt', { input: 'Adopt me' })))

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot.messages).toHaveLength(2)
    expect(snapshot.activeRunId).toBe('run-adopt')
    expect(store.peekActiveRun('sess-1')).toMatchObject({
      runId: 'run-adopt',
      userMessageId: 1,
      loadingMessageId: 2,
    })
  })
})

describe('ChatTranscriptStore — replay (events vs legacy)', () => {
  it('buffers envelopes during replay and folds them on completeReplay', () => {
    store.beginReplay('sess-1')
    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-1', { input: 'Replay Q' })))
    store.ingestEnvelope('sess-1', envelope(2, answerDelta('run-1', 'Replay answer')))
    store.ingestEnvelope('sess-1', envelope(3, runCompleted('run-1', 'Replay answer')))

    // While replaying nothing is projected into the transcript yet.
    const buffering = store.getSnapshot('sess-1')
    expect(buffering.messages).toHaveLength(0)
    expect(buffering.historyReady).toBe(false)
    expect(buffering.hydrationSource).toBe('pending')
    expect(store.peekActiveRun('sess-1')).toBeNull()

    const result = store.completeReplay('sess-1', 0, 'events')
    expect(result).toEqual({ needsLegacyHistory: false })

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot.historyReady).toBe(true)
    expect(snapshot.hydrationSource).toBe('events')
    expect(snapshot.messages).toHaveLength(2)
    expect(snapshot.messages[0]).toMatchObject({ role: 'user', content: 'Replay Q' })
    expect(strategistRow(snapshot.messages)?.isLoading).toBe(false)
    expect(snapshot.isProcessing).toBe(false)
  })

  it('keeps an in-progress replay buffer when the same session is rebound before replay_complete', () => {
    store.beginReplay('sess-1')
    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-1', { input: 'Replay Q' })))

    // React StrictMode / outlet registration can ask the provider to bind the
    // same session again while the socket replay is still in flight. That must
    // not clear the events already buffered for the still-pending replay.
    store.beginReplay('sess-1')

    store.ingestEnvelope('sess-1', envelope(2, answerDelta('run-1', 'Replay answer')))
    store.ingestEnvelope('sess-1', envelope(3, runCompleted('run-1', 'Replay answer')))
    store.completeReplay('sess-1', 0, 'events')

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot.historyReady).toBe(true)
    expect(snapshot.messages).toHaveLength(2)
    expect(snapshot.messages[0]).toMatchObject({ role: 'user', content: 'Replay Q' })
    expect(strategistRow(snapshot.messages)?.content).toBe('Replay answer')
  })

  it('defers to the legacy /history path when the buffer is empty and source is legacy', () => {
    store.beginReplay('sess-legacy')
    const result = store.completeReplay('sess-legacy', 0, 'legacy')

    expect(result).toEqual({ needsLegacyHistory: true })
    const snapshot = store.getSnapshot('sess-legacy')
    expect(snapshot.hydrationSource).toBe('legacy')
    expect(snapshot.historyReady).toBe(false)
  })

  it('marks an empty event-sourced session ready with no messages', () => {
    store.beginReplay('sess-events')
    const events = store.completeReplay('sess-events', 0, 'events')
    expect(events).toEqual({ needsLegacyHistory: false })
    expect(store.getSnapshot('sess-events')).toMatchObject({
      messages: [],
      historyReady: true,
      hydrationSource: 'events',
    })

    store.beginReplay('sess-default')
    const undefinedSource = store.completeReplay('sess-default', 0)
    expect(undefinedSource).toEqual({ needsLegacyHistory: false })
    expect(store.getSnapshot('sess-default')).toMatchObject({
      historyReady: true,
      hydrationSource: 'events',
    })
  })

  it('marks replay ready with a system row when event rebuild throws', () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    store.beginReplay('sess-bad')
    store.ingestEnvelope('sess-bad', envelope(1, runStarted('run-bad', { input: 'Bad history' })))
    store.ingestEnvelope(
      'sess-bad',
      envelope(2, {
        event: 'run_completed',
        run_id: 'run-bad',
        sequence: 3,
      })
    )

    const result = store.completeReplay('sess-bad', 0, 'events')

    expect(result).toEqual({ needsLegacyHistory: false })
    const snapshot = store.getSnapshot('sess-bad')
    expect(snapshot.historyReady).toBe(true)
    expect(snapshot.isProcessing).toBe(false)
    expect(snapshot.messages).toHaveLength(1)
    expect(snapshot.messages[0]).toMatchObject({
      role: 'system',
      ref: 'SYS-REPLAY-ERROR',
    })
    expect(errorSpy).toHaveBeenCalledWith(
      'Failed to rebuild chat history from runtime events:',
      expect.anything()
    )
  })

  it('rehydrates an in-flight final run and keeps tailing live events onto its loading row', () => {
    store.beginReplay('sess-1')
    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-A', { input: 'Q' })))
    store.ingestEnvelope('sess-1', envelope(2, answerDelta('run-A', 'Hello')))
    store.completeReplay('sess-1', 0, 'events')

    let snapshot = store.getSnapshot('sess-1')
    expect(snapshot.messages).toHaveLength(2)
    expect(snapshot.isProcessing).toBe(true)
    expect(snapshot.activeRunId).toBe('run-A')
    expect(strategistRow(snapshot.messages)?.isLoading).toBe(true)
    expect(store.peekActiveRun('sess-1')).toMatchObject({ runId: 'run-A', loadingMessageId: 2 })

    // Live tail continues onto the same loading row.
    store.ingestEnvelope('sess-1', envelope(3, answerDelta('run-A', 'Hello world')))
    snapshot = store.getSnapshot('sess-1')
    expect(textOf(strategistRow(snapshot.messages))).toBe('Hello world')
    expect(snapshot.isProcessing).toBe(true)
    expect(snapshot.activeRunId).toBe('run-A')

    // A duplicate cursor at/below the replay floor is a no-op.
    store.ingestEnvelope('sess-1', envelope(2, answerDelta('run-A', 'Hello')))
    expect(textOf(strategistRow(store.getSnapshot('sess-1').messages))).toBe('Hello world')
  })
})

describe('ChatTranscriptStore — applySessionState', () => {
  const seedCompletedRun = (sessionId: string, runId: string) => {
    store.beginReplay(sessionId)
    store.ingestEnvelope(sessionId, envelope(1, runStarted(runId, { input: 'Vote question' })))
    store.ingestEnvelope(sessionId, envelope(2, answerDelta(runId, 'Answer body')))
    store.ingestEnvelope(sessionId, envelope(3, runCompleted(runId, 'Answer body')))
  }

  it('buffers session-state before historyReady and applies it after replay completes', () => {
    const verifiedAnswer = attributedFor('run-vote', 'Answer body')
    const posthocVerification = {
      result: {
        schema_version: 2,
        verification_id: 'verification-run-vote',
        interaction_id: 'run-vote',
        graph_id: verifiedAnswer.attribution.graph_id,
        graph_hash: verifiedAnswer.attribution.graph_hash,
        run_id: 'run-vote',
        session_id: verifiedAnswer.attribution.session_id,
        document_id: verifiedAnswer.document.document_id,
        document_revision: verifiedAnswer.document.revision,
        algorithm_version: 'snapshot-source-v5',
        input_digest: 'd'.repeat(64),
        status: 'passed',
        generated_confidence: 1,
        verified_confidence: 1,
        checked_citation_count: 1,
        checked_numeric_evidence_count: 1,
        citations: [],
        evidence: [],
      },
      verified_at: '2026-07-22T03:00:00Z',
    }
    store.beginReplay('sess-1')
    // Buffered: historyReady is still false during replay.
    store.applySessionState('sess-1', {
      feedback_votes: { 'run-vote': 1 },
      interactions: [
        {
          interaction_id: 'run-vote',
          proposal_groups: [validProposalGroup()],
          posthoc_verification: posthocVerification,
        },
      ],
    })
    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-vote', { input: 'Vote question' })))
    store.ingestEnvelope('sess-1', envelope(2, answerDelta('run-vote', 'Answer body')))
    store.ingestEnvelope('sess-1', envelope(3, runCompleted('run-vote', 'Answer body')))
    store.completeReplay('sess-1', 0, 'events')

    const strategist = strategistRow(store.getSnapshot('sess-1').messages)
    expect(strategist?.interactionId).toBe('run-vote')
    expect(strategist?.feedback).toBe('up')
    expect(strategist?.proposalGroups).toHaveLength(1)
    expect(strategist?.proposalGroups?.[0]).toMatchObject({ group_id: 'pg-1' })
    expect(strategist?.postHocVerification).toMatchObject({
      result: {
        verificationId: 'verification-run-vote',
        graphHash: verifiedAnswer.attribution.graph_hash,
        status: 'passed',
      },
    })

    // Applying again AFTER historyReady takes effect immediately (-1 → 'down').
    store.applySessionState('sess-1', { feedback_votes: { 'run-vote': -1 } })
    expect(strategistRow(store.getSnapshot('sess-1').messages)?.feedback).toBe('down')
  })

  it('applies session-state immediately when the transcript is already hydrated', () => {
    seedCompletedRun('sess-2', 'run-now')
    store.completeReplay('sess-2', 0, 'events')

    store.applySessionState('sess-2', { feedback_votes: { 'run-now': 1 } })
    expect(strategistRow(store.getSnapshot('sess-2').messages)?.feedback).toBe('up')
  })

  it('rejects persisted verification for a different answer graph', () => {
    seedCompletedRun('sess-3', 'run-now')
    store.completeReplay('sess-3', 0, 'events')

    store.applySessionState('sess-3', {
      interactions: [
        {
          interaction_id: 'run-now',
          posthoc_verification: {
            result: {
              interaction_id: 'run-now',
              verification_id: 'verification-stale',
              graph_hash: 'f'.repeat(64),
            },
            verified_at: '2026-07-22T03:00:00Z',
          },
        },
      ],
    })

    expect(strategistRow(store.getSnapshot('sess-3').messages)?.postHocVerification).toBeUndefined()
  })
})

describe('ChatTranscriptStore — LRU eviction', () => {
  it('evicts the oldest unprotected, non-running session and never the protected one', () => {
    const onEvict = vi.fn()
    const lruStore = new ChatTranscriptStore({ maxSessions: 2, onEvict })

    lruStore.setActiveSession('protected')
    lruStore.allocateMessageId('idle-old')
    lruStore.allocateMessageId('idle-new')

    expect(onEvict).toHaveBeenCalledTimes(1)
    expect(onEvict).toHaveBeenCalledWith('idle-old')
    expect(onEvict).not.toHaveBeenCalledWith('protected')
    // Protected session is still resident (a distinct, non-EMPTY snapshot).
    expect(lruStore.getSnapshot('protected')).not.toBe(EMPTY_SESSION_SNAPSHOT)
  })

  it('never evicts a session with an active run', () => {
    const onEvict = vi.fn()
    const lruStore = new ChatTranscriptStore({ maxSessions: 2, onEvict })

    lruStore.startLocalTurn('running', { requestId: 'req-1', query: 'Q' })
    lruStore.allocateMessageId('idle-1')
    lruStore.allocateMessageId('idle-2')

    expect(onEvict).toHaveBeenCalledTimes(1)
    expect(onEvict).toHaveBeenCalledWith('idle-1')
    expect(onEvict).not.toHaveBeenCalledWith('running')
    expect(lruStore.peekActiveRun('running')).not.toBeNull()
  })
})

describe('ChatTranscriptStore — cancelActiveRun', () => {
  it('removes the loading row (and user row) when removeLoadingMessage is set', () => {
    store.startLocalTurn('sess-1', { requestId: 'req-1', query: 'Q' })
    store.cancelActiveRun('sess-1', { removeLoadingMessage: true })

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot.messages).toHaveLength(0)
    expect(snapshot.isProcessing).toBe(false)
    expect(snapshot.activeRunId).toBeNull()
    expect(snapshot.lastRunOutcome).toBe('cancelled')
    expect(store.peekActiveRun('sess-1')).toBeNull()
  })

  it('marks the loading row sse-complete by default and stops processing', () => {
    store.startLocalTurn('sess-1', { requestId: 'req-1', query: 'Q' })
    store.ingestEnvelope('sess-1', envelope(1, runStarted('run-stop', { input: 'Q' })))
    store.ingestEnvelope(
      'sess-1',
      envelope(2, {
        event: 'tool_call',
        run_id: 'run-stop',
        sequence: 1,
        node: 'tool_execution',
        call_id: 'call-running',
        tool_name: 'ledger_read',
        arguments: {},
      })
    )
    store.ingestTransientEvent('sess-1', answerPreview('run-stop', 'partial answer'))
    store.cancelActiveRun('sess-1')

    const snapshot = store.getSnapshot('sess-1')
    expect(snapshot.messages).toHaveLength(2)
    expect(snapshot.isProcessing).toBe(false)
    const strategist = strategistRow(snapshot.messages)
    expect(strategist?.isLoading).toBe(false)
    expect(strategist?.sseComplete).toBe(true)
    expect(strategist?.answerPreview).toBeUndefined()
    expect(strategist?.runTimeline).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          kind: 'tool',
          callId: 'call-running',
          step: expect.objectContaining({
            action: 'Failed ledger_read: Stopped by user',
            metadata: expect.objectContaining({ status: 'error', summary: 'Stopped by user' }),
          }),
        }),
      ])
    )
    expect(store.peekActiveRun('sess-1')).toBeNull()
  })
})
