import { BrowserClient, Scope, defaultStackParser } from '@sentry/react'
import { expect, it, vi } from 'vitest'
import { ChatTranscriptStore } from '@/pages/ChatPage/chatTranscriptStore'
import { ChatWsClient } from '@/shared/api/ws'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { annotateFailure, enrichSentryEvent } from '../../../packages/telemetry/sentry'

const capture = vi.hoisted(() => vi.fn())
vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: capture, recoverTelemetryFailure: vi.fn() }))

it.each(['decode', 'transcript'])('captures %s stack and operation without serializing the transcript', async (kind) => {
  const envelopes: unknown[] = []
  const client = new BrowserClient({
    dsn: 'https://public@example.com/1', stackParser: defaultStackParser,
    integrations: [],
    beforeSend: (event, hint) => enrichSentryEvent(event as unknown as Record<string, unknown>, hint) as unknown as typeof event,
    transport: () => ({ send: async (envelope) => { envelopes.push(envelope); return { statusCode: 200 } }, flush: async () => true }),
  })
  const scope = new Scope()
  scope.setClient(client)
  scope.setUser({ id: 'user-1', username: 'test-user' })
  capture.mockImplementation((error) => scope.captureException(error))
  let original: Error | undefined
  const store = new ChatTranscriptStore()
  try {
    if (kind === 'decode') {
      ChatWsClient.parseHistoryNotifications([{
        method: 'vestry/tool/result', seq: 17,
        params: { run_id: 'run', output: '完整输入'.repeat(20000) + 'END_CANARY',
          headers: [['Authorization', 'Bearer SECRET_CANARY']] },
      }])
    } else {
      store.beginReplay('thread')
      store.ingestCanonical('thread', { type: 'turn/started', threadId: 'thread', turn: {
        id: 'run', items: [], itemsView: 'full', error: null, status: 'inProgress',
        startedAt: 1, completedAt: null, durationMs: null,
      } }, 1)
      const answer = attributedAnswerFixture('Recorded answer', { runId: 'run', sessionId: 'wrong-session' })
      store.ingestSidecarEnvelope('thread', {
        globalSeq: 17, event: { event: 'answer_document', run_id: 'run', sequence: 17, node: null,
          ...answer, final_response_identity: { item_id: 'final', response_id: null,
            output_index: 0, provider_turn: 0, phase: 'final_answer' } },
      })
      await store.completeReplayAsync('thread', 17)
    }
  } catch (error) {
    original = error as Error
    if (kind === 'transcript') {
      annotateFailure(error, 'chat.frame.project', { request_id: 'subscribe-1' })
      scope.captureException(error)
    }
  }
  expect(original).toBeInstanceOf(Error)
  await client.flush()
  const items = (envelopes as [unknown, [{ type: string; filename?: string }, unknown][]][]).flatMap((envelope) => envelope[1])
  expect(items.filter(([header]) => header.type === 'event')).toHaveLength(1)
  expect(items.map(([item]) => item.type)).toEqual(['event'])
  expect(items[0][1]).toMatchObject({
    user: { id: 'user-1' },
    exception: { values: [{ type: original!.name }] },
    contexts: { failure: { operation: expect.stringContaining('chat.') } },
  })
  if (kind === 'transcript') expect(items[0][1]).toHaveProperty('exception.values.0.stacktrace.frames')
  else expect(items[0][1]).toHaveProperty('contexts.validation.codes')
  expect(JSON.stringify(items)).not.toMatch(/END_CANARY|SECRET_CANARY|Recorded answer/)
  store.clearAll()
  await client.close()
})
