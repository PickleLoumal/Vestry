import { createHash } from 'node:crypto'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as contracts from '@vestry/runtime-contracts'
import type { RuntimeEnvelope } from '@/shared/api/streaming'
import { ChatWsClient, type CanonicalChatNotification, type ChatTurnWire } from '@/shared/api/ws'
import { ChatTranscriptStore } from '../chatTranscriptStore'
import { chatPageActions, chatPageReducer } from '../chatPageReducer'

const identity = { item_id: 'answer', response_id: null, output_index: 0, provider_turn: 0,
  phase: 'final_answer' as const }
const turn = (status: ChatTurnWire['status']): ChatTurnWire => ({
  id: 'run', items: [], itemsView: 'notLoaded', status, error: null,
  startedAt: 1, completedAt: status === 'inProgress' ? null : 2, durationMs: null,
})
const start: CanonicalChatNotification[] = [
  { type: 'turn/started', threadId: 'session', turn: turn('inProgress') },
  { type: 'item/started', threadId: 'session', turnId: 'run', startedAtMs: 1,
    item: { type: 'agentMessage', id: 'answer', phase: 'final_answer', text: '' } },
]
const answer = (revision = 1, text = 'The complete verified answer.') => {
  const value = contracts.createClientTextAnswer({ text, documentId: 'document', runId: 'run', sessionId: 'session' })
  const { digest: _digest, ...document } = { ...value.document, revision }
  const { graph_hash: _hash, ...attribution } = { ...value.attribution, revision }
  const hash = (payload: unknown) => createHash('sha256').update(contracts.canonicalJsonString(payload)).digest('hex')
  return { document: { ...document, digest: hash(document) }, attribution: { ...attribution, graph_hash: hash(attribution) } }
}
const envelope = (value = answer(), globalSeq = 3): RuntimeEnvelope => ({
  globalSeq, event: { event: 'answer_document', run_id: 'run', sequence: globalSeq, node: null,
    ...value, final_response_identity: identity },
})
const stores: ChatTranscriptStore[] = []
const makeStore = (started = true) => {
  const store = new ChatTranscriptStore()
  stores.push(store)
  if (started) {
    store.reset('session')
    start.forEach((frame, index) => store.ingestCanonical('session', frame, index + 1))
  }
  return store
}
const row = (store: ChatTranscriptStore) => store.getSnapshot('session').messages.at(-1)!
afterEach(() => { stores.splice(0).forEach(store => store.clearAll()); vi.restoreAllMocks() })

describe('complete answer publication boundary', () => {
  it.each(['fork', 'grandchild'])('replays inherited provenance in %s and its replica without changing hashes', (threadId) => {
    const store = makeStore(false)
    store.beginReplay(threadId)
    start.forEach((frame, index) => store.ingestCanonical(threadId, { ...frame, threadId }, index + 1))
    const value = envelope()
    const frames = ChatWsClient.parseHistoryNotifications([{
      method: 'vestry/answer/document', seq: 3, params: value.event,
      scope: { threadId, turnId: 'run' },
    }])
    for (const frame of frames) {
      if (frame.kind === 'sidecar') store.ingestSidecarEnvelope(threadId, frame.envelope)
    }
    store.completeReplay(threadId, 3)
    const inherited = store.getSnapshot(threadId).messages.at(-1)!
    expect(inherited.attribution).toEqual(answer().attribution)
    expect(inherited.document).toEqual(answer().document)
    expect(inherited.attribution?.session_id).toBe('session')
    const replica = store.exportReplica(threadId)
    const follower = makeStore(false)
    expect(follower.importReplica(threadId, replica)).toBe(true)
    expect(follower.getSnapshot(threadId).messages.at(-1)?.attribution).toEqual(inherited.attribution)
    expect(follower.importReplica('unrelated', replica)).toBe(false)
  })

  it.each([
    undefined,
    { threadId: 'unrelated', turnId: 'run' },
    { threadId: 'fork', turnId: 'wrong-turn' },
  ])('rejects missing or mismatched inherited delivery scope without replacing cached history', async (scope) => {
    const store = makeStore()
    store.ingestSidecarEnvelope('session', envelope())
    const before = row(store)
    store.beginReplay('session')
    start.forEach((frame, index) => store.ingestCanonical('session', frame, index + 1))
    const foreign = contracts.createClientTextAnswer({
      text: 'Foreign answer', documentId: 'foreign', runId: 'run', sessionId: 'other',
    })
    store.ingestSidecarEnvelope('session', { ...envelope(foreign), scope })
    await expect(store.completeReplayAsync('session', 3)).rejects.toThrow()
    expect(row(store).document).toEqual(before.document)
  })

  it('still rejects a scoped answer whose document and graph are unbound', () => {
    const value = envelope()
    if (value.event.event !== 'answer_document') throw new Error('fixture')
    value.event.attribution.document_id = 'wrong-document'
    expect(() => ChatWsClient.parseHistoryNotifications([{
      method: 'vestry/answer/document', seq: 3, params: value.event,
      scope: { threadId: 'fork', turnId: 'run' },
    }])).toThrow()
  })

  it('rejects a wire scope for another subscription before advancing its cursor', () => {
    const onSidecarEnvelope = vi.fn()
    const onProtocolViolation = vi.fn()
    const client = new ChatWsClient({ onSidecarEnvelope, onProtocolViolation })
    const decoder = client as unknown as { sessionId: string; handleEnvelope(data: unknown): void }
    decoder.sessionId = 'session'
    decoder.handleEnvelope({ method: 'vestry/answer/document', seq: 3,
      params: envelope().event, scope: { threadId: 'other', turnId: 'run' } })
    expect(onProtocolViolation).toHaveBeenCalledOnce()
    expect(onSidecarEnvelope).not.toHaveBeenCalled()
    expect(client.getLastSeq()).toBe(0)
  })

  it('passes an already validated typed pair through store and reducer without reparsing', () => {
    const store = makeStore()
    const value = answer()
    const parse = vi.spyOn(contracts, 'parseAttributedAnswer')
    store.ingestSidecarEnvelope('session', envelope(value))
    expect(parse).not.toHaveBeenCalled()
    expect(row(store).document).toBe(value.document)
    expect(row(store).attribution).toBe(value.attribution)
    parse.mockClear()
    const reduced = chatPageReducer([row(store)], chatPageActions.setAttributedAnswer(
      row(store).id, 'answer', 'live', value.document, value.attribution))
    expect(parse).not.toHaveBeenCalled()
    expect(reduced[0].document).toBe(value.document)
    expect(reduced[0].attribution).toBe(value.attribution)
  })

  it('validates a full answer exactly once through the real WS decoder and store', () => {
    const store = makeStore()
    const value = envelope()
    const fullParse = vi.spyOn(contracts.AttributedAnswerSchema, 'safeParse')
    const client = new ChatWsClient({
      onSidecarEnvelope: incoming => store.ingestSidecarEnvelope('session', incoming),
    })
    const receive = (client as unknown as { handleEnvelope(data: unknown): void }).handleEnvelope.bind(client)
    receive({ method: 'vestry/answer/document', seq: 3, params: value.event })
    expect(fullParse).toHaveBeenCalledOnce()
    expect(row(store).document).toEqual(value.event.event === 'answer_document' ? value.event.document : null)
    expect(row(store).content).toBe('The complete verified answer.')
  })

  it('validates a legitimate cloned full replica once and keeps its complete document', () => {
    const owner = makeStore()
    owner.ingestSidecarEnvelope('session', envelope())
    const replica = owner.exportReplica('session')
    const follower = makeStore(false)
    const parse = vi.spyOn(contracts, 'parseAttributedAnswer')
    expect(follower.importReplica('session', replica)).toBe(true)
    expect(parse).toHaveBeenCalledOnce()
    expect(row(follower).document).toEqual(row(owner).document)
    expect(row(follower).document).not.toBe(replica.snapshot.messages.at(-1)?.document)
    expect(row(follower).answerRevealOrigin).toBe('immediate')
  })

  it.each(['invalid document', 'unbound graph', 'missing attribution'] as const)('rejects an %s replica without throwing or replacing the resident transcript', invalid => {
    const owner = makeStore()
    owner.ingestSidecarEnvelope('session', envelope())
    const replica = owner.exportReplica('session')
    const message = replica.snapshot.messages.at(-1)!
    if (invalid === 'invalid document') message.document = { ...message.document!, schema_version: 1 } as unknown as contracts.AnswerDocument
    if (invalid === 'unbound graph') message.attribution = { ...message.attribution!, document_id: 'wrong-document' }
    if (invalid === 'missing attribution') message.attribution = null
    const follower = makeStore(false)
    follower.reset('session')
    const before = follower.getSnapshot('session')
    expect(() => expect(follower.importReplica('session', replica)).toBe(false)).not.toThrow()
    expect(follower.getSnapshot('session')).toBe(before)
  })

  it('ignores a lower canonical revision and repeated exact publication', () => {
    const store = makeStore()
    store.ingestSidecarEnvelope('session', envelope(answer(2)))
    const published = row(store)
    store.ingestSidecarEnvelope('session', envelope(answer(1, 'Older answer.'), 4))
    expect(row(store)).toBe(published)
    store.ingestSidecarEnvelope('session', envelope(answer(2), 5))
    expect(row(store)).toBe(published)
  })

  it('rejects conflicting same-revision publication and ends busy while preserving the last valid answer', () => {
    const store = makeStore()
    store.ingestSidecarEnvelope('session', envelope())
    const document = row(store).document
    store.ingestSidecarEnvelope('session', envelope(answer(1, 'Conflicting answer.'), 4))
    expect(row(store).document).toBe(document)
    expect(row(store).streamComplete).toBe(true)
    expect(store.getSnapshot('session').isProcessing).toBe(false)
  })

  it('rejects old projection checkpoints and repairs a damaged same-cursor materialization', () => {
    const owner = makeStore()
    owner.ingestSidecarEnvelope('session', envelope())
    const healthy = owner.exportReplica('session')
    const follower = makeStore(false)
    expect(follower.importReplica('session', { ...healthy, projectionVersion: 0 })).toBe(false)
    const damaged = structuredClone(healthy)
    damaged.materializationId = 'damaged'
    damaged.snapshot.messages = damaged.snapshot.messages.map(message => ({ ...message, document: null, attribution: null, content: '' }))
    expect(follower.importReplica('session', damaged)).toBe(true)
    expect(follower.importReplica('session', healthy)).toBe(true)
    expect(row(follower).document).toEqual(row(owner).document)
  })

  it('settles a follower after failed recovery while preserving its last full answer', () => {
    const owner = makeStore()
    owner.ingestSidecarEnvelope('session', envelope())
    const follower = makeStore(false)
    follower.importReplica('session', owner.exportReplica('session'))
    const document = row(follower).document
    owner.failReplay('session', 'Recovery failed', true)
    follower.importReplica('session', owner.exportReplica('session'))
    expect(follower.getSnapshot('session')).toMatchObject({ isProcessing: false, historyError: 'Recovery failed' })
    expect(row(follower).document).toBe(document)
    expect(row(follower).streamComplete).toBe(true)
  })
})
