import { createHash } from 'node:crypto'
import { describe, expect, it } from 'vitest'
import { canonicalJsonString, createClientTextAnswer } from '@vestry/runtime-contracts'
import { ChatWsClient } from '@/shared/api/ws'
import type { RuntimeEnvelope } from '@/shared/api/streaming'
import { ChatTranscriptStore } from '../chatTranscriptStore'

describe('related follow-up publication and restore', () => {
  it('preserves the visible suggestions through WS decoding, completion and replica restore', () => {
    const session = 'followups-session'
    const store = new ChatTranscriptStore()
    const restored = new ChatTranscriptStore()
    try {
      store.reset(session)
      store.ingestCanonical(session, {
        type: 'turn/started', threadId: session,
        turn: { id: 'run', items: [], itemsView: 'notLoaded', status: 'inProgress',
          error: null, startedAt: 1, completedAt: null, durationMs: null },
      }, 1)
      store.ingestCanonical(session, {
        type: 'item/started', threadId: session, turnId: 'run', startedAtMs: 1,
        item: { type: 'agentMessage', id: 'answer', phase: 'final_answer', text: '' },
      }, 2)
      const answer = createClientTextAnswer({
        text: 'The explanation is complete.', documentId: 'document', runId: 'run', sessionId: session,
      })
      const suggestions = [
        'Why does that happen?',
        'Compare this with the other approach.',
        'How would this work in practice?',
      ].map(label => ({ kind: 'question' as const, label, prompt: label }))
      const { digest: _digest, ...content } = answer.document
      const documentContent = { ...content, suggested_actions: suggestions }
      const document = { ...documentContent, digest: createHash('sha256')
        .update(canonicalJsonString(documentContent)).digest('hex') }
      const payload = {
        event: 'answer_document', run_id: 'run', sequence: 3, node: null,
        document, attribution: answer.attribution,
        final_response_identity: { item_id: 'answer', response_id: null,
          output_index: 0, provider_turn: 0, phase: 'final_answer' },
      }
      const client = new ChatWsClient({
        onSidecarEnvelope: (incoming: RuntimeEnvelope) => store.ingestSidecarEnvelope(session, incoming),
      })
      // Exercise the same decoder entry used by the publication-boundary tests.
      const receive = (client as unknown as { handleEnvelope(data: unknown): void }).handleEnvelope.bind(client)
      receive({ method: 'vestry/answer/document', params: payload, seq: 3 })
      store.ingestCanonical(session, {
        type: 'turn/completed', threadId: session,
        turn: { id: 'run', items: [], itemsView: 'notLoaded', status: 'completed',
          error: null, startedAt: 1, completedAt: 2, durationMs: 1 },
      }, 4)
      expect(store.getSnapshot(session).messages.at(-1)?.document?.suggested_actions).toEqual(suggestions)
      expect(restored.importReplica(session, store.exportReplica(session))).toBe(true)
      const message = restored.getSnapshot(session).messages.at(-1)!
      expect(message.document?.suggested_actions).toEqual(suggestions)
      expect(message.streamComplete).toBe(true)
      expect(message.content).toBe('The explanation is complete.')
    } finally {
      store.clearAll()
      restored.clearAll()
    }
  })
})
