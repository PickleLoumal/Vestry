import { afterEach, describe, expect, it, vi } from 'vitest'
import { MaterializedToolEvidenceSchema } from '@vestry/runtime-contracts'
import { parseRuntimeStreamEvent } from '@/shared/api/streaming'
import fixtures from '@/test/fixtures/literalFrontierEvents.json'
import { createLiveEvidenceIndex } from '@/components/widgets/liveEvidenceReferences'
import { ChatTranscriptStore } from '../chatTranscriptStore'
import { chatPageActions } from '../chatPageReducer'

const evidence = MaterializedToolEvidenceSchema.parse(fixtures[1].event.added[0])
const stores: ChatTranscriptStore[] = []
afterEach(() => stores.splice(0).forEach((store) => store.clearAll()))
const tick = () => new Promise((resolve) => setTimeout(resolve, 0))

function begin(store: ChatTranscriptStore) {
  store.ingestCanonical(
    'thread',
    {
      type: 'turn/started',
      threadId: 'thread',
      turn: {
        id: 'run',
        status: 'inProgress',
        items: [],
        itemsView: 'full',
        error: null,
        startedAt: 1,
        completedAt: null,
        durationMs: null,
      },
    },
    1
  )
  store.ingestSidecarEnvelope('thread', {
    globalSeq: 2,
    event: parseRuntimeStreamEvent({
      event: 'evidence_frontier_updated',
      run_id: 'run',
      sequence: 1,
      frontier_version: 1,
      frontier_size: 200002,
      cause_call_id: 'call',
      frontier: { run_id: 'run', session_id: 'origin', counts: { evidence: 200002 } },
      proof_status: 'available',
      proof_attempts: 1,
    }),
  })
}

function text(store: ChatTranscriptStore, content: string) {
  const message = store.getSnapshot('thread').messages[0]
  store.dispatch(
    'thread',
    chatPageActions.setCanonicalAssistantItem(message.id, 'answer', content, 'live')
  )
}

describe('claim check presentation reads', () => {
  it('resolves visible references after another window imports a replay replica', async () => {
    const source = new ChatTranscriptStore()
    stores.push(source)
    source.beginReplay('thread')
    begin(source)
    await source.completeReplayAsync('thread', 2)
    text(source, '[value:v1]')
    const resolveEvidence = vi.fn(async () => ({ v1: evidence }))
    const follower = new ChatTranscriptStore({ resolveEvidence })
    stores.push(follower)
    expect(follower.importReplica('thread', source.exportReplica('thread'))).toBe(true)
    await tick()
    expect(resolveEvidence).toHaveBeenCalledExactlyOnceWith('thread', 'run', 1, ['v1'])
    expect(follower.getSnapshot('thread').messages[0].liveEvidence).toHaveLength(1)
  })

  it.each([false, true])('recovers a failed read at the same frontier, including reconnect during flight=%s', async (duringRead) => {
    let reject!: (error: Error) => void
    const resolveEvidence = vi.fn()
      .mockImplementationOnce(() => new Promise((_, fail) => { reject = fail }))
      .mockResolvedValue({ v1: evidence })
    const store = new ChatTranscriptStore({ resolveEvidence })
    stores.push(store)
    begin(store)
    text(store, '[value:v1]')
    await tick()
    if (duringRead) store.resumeEvidenceReads()
    reject(new TypeError('synthetic transport failure'))
    await tick()
    if (!duringRead) {
      text(store, 'still waiting for [value:v1]')
      await tick()
      expect(resolveEvidence).toHaveBeenCalledTimes(1)
      store.resumeEvidenceReads('thread')
      await tick()
    }
    expect(resolveEvidence).toHaveBeenCalledTimes(2)
    expect(resolveEvidence).toHaveBeenLastCalledWith('thread', 'run', 1, ['v1'])
    expect(store.getSnapshot('thread').messages[0].liveEvidence).toHaveLength(1)
  })

  it('does not spin on a missing reference and resolves it at the next frontier', async () => {
    const resolveEvidence = vi.fn().mockResolvedValueOnce({}).mockResolvedValue({ v1: evidence })
    const store = new ChatTranscriptStore({ resolveEvidence })
    stores.push(store)
    begin(store)
    text(store, '[value:v1]')
    await tick()
    await tick()
    expect(resolveEvidence).toHaveBeenCalledTimes(1)
    const message = store.getSnapshot('thread').messages[0]
    store.dispatch(
      'thread',
      chatPageActions.setEvidenceFrontier(message.id, {
        runId: 'run',
        version: 3,
      })
    )
    await tick()
    expect(resolveEvidence).toHaveBeenLastCalledWith('thread', 'run', 3, ['v1'])
    expect(store.getSnapshot('thread').messages[0].liveEvidence).toHaveLength(1)
  })

  it.each([false, true])('fetches only displayed references, with replay=%s', async (replay) => {
    const resolveEvidence = vi.fn(async (_session, _run, _version, refs: string[]) =>
      Object.fromEntries(refs.map((ref) => [ref, evidence]))
    )
    const store = new ChatTranscriptStore({ resolveEvidence })
    stores.push(store)
    if (replay) store.beginReplay('thread')
    begin(store)
    if (replay) await store.completeReplayAsync('thread', 2)
    await tick()
    expect(resolveEvidence).not.toHaveBeenCalled()
    const reference = `vql://results/${'a'.repeat(32)}#/rows/0/amount`
    text(store, `[Amount](value:${reference})`)
    await tick()
    await tick()
    expect(resolveEvidence).toHaveBeenCalledExactlyOnceWith('thread', 'run', 1, [reference])
    const message = store.getSnapshot('thread').messages[0]
    expect(
      createLiveEvidenceIndex(message.liveEvidence ?? []).get(reference)?.item.evidence_id
    ).toBe(evidence.item.evidence_id)
    text(store, `[Amount](value:${reference}), same again [value:${reference}]`)
    await tick()
    expect(resolveEvidence).toHaveBeenCalledTimes(1)
  })

  it('does not apply an old read to a replaced conversation', async () => {
    let finish!: (value: Record<string, typeof evidence>) => void
    const resolveEvidence = vi.fn(
      () =>
        new Promise<Record<string, typeof evidence>>((resolve) => {
          finish = resolve
        })
    )
    const store = new ChatTranscriptStore({ resolveEvidence })
    stores.push(store)
    begin(store)
    text(store, '[value:v1]')
    await tick()
    store.reset('thread')
    finish({ v1: evidence })
    await tick()
    expect(store.getSnapshot('thread').messages).toEqual([])
  })

  it('loads a multi-batch selection once per reference without rereading the catalog', async () => {
    const resolveEvidence = vi.fn(async (_session, _run, _version, refs: string[]) =>
      Object.fromEntries(refs.map((ref) => [ref, evidence]))
    )
    const store = new ChatTranscriptStore({ resolveEvidence })
    stores.push(store)
    begin(store)
    text(store, Array.from({ length: 260 }, (_, i) => `[value:v${i + 1}]`).join(' '))
    for (let i = 0; i < 5; i++) await tick()
    expect(resolveEvidence.mock.calls.map((call) => call[3].length)).toEqual([128, 128, 4])
    expect(new Set(resolveEvidence.mock.calls.flatMap((call) => call[3])).size).toBe(260)
  })
})
