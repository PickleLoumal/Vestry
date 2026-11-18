import 'fake-indexeddb/auto'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { type ChatTurnSubmission, QueuedFollowUpsStore } from '../chatTurnQueue'

const submission = (id: string, query: string): ChatTurnSubmission => ({
  clientUserMessageId: id,
  query,
  mentions: [],
  model: 'model',
  effort: 'high',
  createdAt: 1,
})

const boundQueue = async (): Promise<QueuedFollowUpsStore> => {
  const queue = new QueuedFollowUpsStore()
  await queue.bindActor(crypto.randomUUID())
  return queue
}

class TestBroadcastChannel {
  private static readonly channels = new Map<string, Set<TestBroadcastChannel>>()
  onmessage: ((event: MessageEvent) => void) | null = null

  constructor(private readonly name: string) {
    const channels = TestBroadcastChannel.channels.get(name) ?? new Set()
    channels.add(this)
    TestBroadcastChannel.channels.set(name, channels)
  }

  postMessage(data: unknown): void {
    for (const channel of TestBroadcastChannel.channels.get(this.name) ?? []) {
      if (channel !== this) channel.onmessage?.({ data } as MessageEvent)
    }
  }

  close(): void {
    TestBroadcastChannel.channels.get(this.name)?.delete(this)
  }

  static reset(): void {
    TestBroadcastChannel.channels.clear()
  }
}

beforeEach(() => {
  TestBroadcastChannel.reset()
  vi.stubGlobal('BroadcastChannel', TestBroadcastChannel)
  Object.defineProperty(navigator, 'locks', {
    configurable: true,
    value: {
      request: async <T>(_name: string, callback: () => Promise<T> | T): Promise<T> => callback(),
    },
  })
})

describe('QueuedFollowUpsStore', () => {
  it('retains an uncertain owner receipt once and canonical replay consumes the same client id', async () => {
    const queue = new QueuedFollowUpsStore()
    const actor = crypto.randomUUID()
    await queue.bindActor(actor)
    const pending = submission('uncertain-client', 'preserve this input')
    await queue.retainFailedSubmission(actor, 'uncertain-fork', pending)
    await queue.retainFailedSubmission(actor, 'uncertain-fork', pending)
    expect(queue.snapshot('uncertain-fork').items).toHaveLength(1)
    expect(queue.recoverAfterReplay('uncertain-fork')).toBeNull()
    expect(queue.snapshot('uncertain-fork').pausedReason).toBe('sendFailed')
    queue.observeTurnStarted('uncertain-fork', 'canonical-turn', pending.clientUserMessageId)
    queue.settle('uncertain-fork', 'canonical-turn', 'completed')
    expect(queue.snapshot('uncertain-fork').items).toEqual([])
    expect(queue.snapshot('uncertain-fork').startPending).toBe(false)
    expect(queue.recoverAfterReplay('uncertain-fork')).toBeNull()
  })

  it('cannot recover an old actor receipt into a newly signed-in actor queue', async () => {
    const queue = new QueuedFollowUpsStore()
    const original = crypto.randomUUID()
    await queue.bindActor(original)
    await queue.bindActor(crypto.randomUUID())
    await expect(queue.retainFailedSubmission(original, 'private-fork', submission('old', 'private input')))
      .rejects.toThrow('Chat account changed')
    expect(queue.snapshot('private-fork').items).toEqual([])
  })

  it('keeps independent failed inputs retryable when one item is removed', async () => {
    const queue = new QueuedFollowUpsStore()
    const actor = crypto.randomUUID()
    await queue.bindActor(actor)
    await queue.retainFailedSubmission(actor, 'thread', submission('one', 'first unknown'))
    await queue.retainFailedSubmission(actor, 'thread', submission('two', 'second unknown'))
    queue.restoreQueued('thread', 0, submission('failed', 'known rejection'), 'sendFailed')
    expect(queue.snapshot('thread').pausedReason).toBe('sendFailed')
    queue.takeQueued('thread', 'failed')
    expect(queue.snapshot('thread').pausedReason).toBe('sendFailed')
    expect(queue.recoverAfterReplay('thread')).toBeNull()
    queue.acknowledgeInputReceipt('thread', 'one')
    expect(queue.snapshot('thread').pausedReason).toBe('sendFailed')
    queue.acknowledgeInputReceipt('thread', 'two')
    expect(queue.snapshot('thread')).toMatchObject({ startPending: false, items: [], pausedReason: null })
  })
  it.each(['completed', 'interrupted', 'failed'] as const)(
    'does not resurrect a canonically committed start after %s when its RPC settles late',
    async (outcome) => {
      const queue = await boundQueue()
      const first = submission('committed', 'already accepted')
      queue.route('thread', first)
      queue.observeTurnStarted('thread', 'turn-1', first.clientUserMessageId)
      queue.settle('thread', 'turn-1', outcome)
      queue.resolveStart('thread', first, 'turn-1')
      expect(queue.snapshot('thread')).toMatchObject({ activeTurnId: null, startPending: false, items: [] })
      expect(queue.route('thread', submission('next', 'next question')).kind).toBe('start')
      await queue.withTransportLock('thread', () => undefined)
      queue.dispose()
    }
  )

  it('does not restore a committed input when acknowledgement follows its user item', async () => {
    const queue = await boundQueue()
    const first = submission('committed', 'already accepted')
    queue.route('thread', first)
    queue.observeTurnStarted('thread', 'turn-1', first.clientUserMessageId)
    queue.resolveStart('thread', first, 'turn-1')
    expect(queue.snapshot('thread').startPending).toBe(false)
    queue.settle('thread', 'turn-1', 'interrupted')
    expect(queue.snapshot('thread').items).toHaveLength(0)
    await queue.withTransportLock('thread', () => undefined)
    queue.dispose()
  })

  it.each(['completed', 'interrupted', 'failed'] as const)(
    'does not persist an empty queue while replaying historical %s turns',
    async (outcome) => {
      const queue = await boundQueue()
      const put = vi.spyOn(IDBObjectStore.prototype, 'put')
      for (let index = 0; index < 100; index++) {
        queue.observeTurnStarted('thread', `turn-${index}`, null)
        queue.observeTurnStarted('thread', `turn-${index}`, `user-${index}`)
        await queue.settleForTransport('thread', `turn-${index}`, outcome)
      }
      await queue.withTransportLock('thread', () => undefined)
      expect(put).not.toHaveBeenCalled()
      expect(queue.snapshot('thread')).toMatchObject({ activeTurnId: null, startPending: false, items: [] })
      put.mockRestore()
      queue.dispose()
    }
  )

  it('persists the outstanding input and its commitment, without writing admission runtime state', async () => {
    const queue = await boundQueue()
    const put = vi.spyOn(IDBObjectStore.prototype, 'put')
    const first = submission('pending', 'survive reconnect')
    queue.route('thread', first)
    await queue.withTransportLock('thread', () => undefined)
    expect(put).toHaveBeenCalledTimes(1)
    queue.resolveStart('thread', first, 'turn-1')
    await queue.withTransportLock('thread', () => undefined)
    expect(put).toHaveBeenCalledTimes(1)
    expect(queue.snapshot('thread')).toMatchObject({ activeTurnId: 'turn-1', startPending: true })
    queue.observeTurnStarted('thread', 'turn-1', first.clientUserMessageId)
    await queue.withTransportLock('thread', () => undefined)
    expect(put).toHaveBeenCalledTimes(2)
    expect(put.mock.calls.at(-1)?.[0]).toMatchObject({ threads: {} })
    put.mockRestore()
    queue.dispose()
  })

  it('hides an accepted steer until the matching canonical user item commits', async () => {
    const queue = await boundQueue()
    queue.setQueueingPreference('thread', 'steer')
    const first = submission('first', 'start')
    queue.route('thread', first)
    queue.resolveStart('thread', first, 'turn-1')

    expect(queue.route('thread', submission('steer', 'more context'))).toEqual(
      expect.objectContaining({ kind: 'steer', turnId: 'turn-1' })
    )
    expect(queue.resolveSteer('thread', 'steer')).toBe(true)
    expect(queue.snapshot('thread').pendingSteers).toBe(1)
    expect(queue.snapshot('thread').items).toHaveLength(0)
    expect(queue.commitSteer('thread', 'different')).toBeNull()
    expect(queue.commitSteer('thread', 'steer')?.query).toBe('more context')
    expect(queue.snapshot('thread').items).toHaveLength(0)
  })

  it('pauses every uncommitted input independently after interruption', async () => {
    const queue = await boundQueue()
    queue.setQueueingPreference('thread', 'steer')
    const first = submission('first', 'start')
    queue.route('thread', first)
    queue.resolveStart('thread', first, 'turn-1')
    queue.observeTurnStarted('thread', 'turn-1', 'first')
    queue.route('thread', submission('pending', 'pending steer'))
    queue.resolveSteer('thread', 'pending')
    queue.setQueueingPreference('thread', 'queue')
    queue.route('thread', submission('queued', 'queued input'))

    expect(queue.settle('thread', 'turn-1', 'interrupted')).toEqual({ next: null })
    expect(queue.snapshot('thread')).toEqual(
      expect.objectContaining({
        activeTurnId: null,
        pausedReason: 'interrupted',
        items: [
          expect.objectContaining({
            delivery: 'queued',
            pausedReason: 'interrupted',
            submission: expect.objectContaining({ clientUserMessageId: 'pending' }),
          }),
          expect.objectContaining({
            delivery: 'queued',
            pausedReason: 'interrupted',
            submission: expect.objectContaining({ clientUserMessageId: 'queued' }),
          }),
        ],
      })
    )

    const resumed = queue.resumeInterrupted('thread')
    expect(resumed?.clientUserMessageId).not.toBe('pending')
    expect(resumed?.query).toBe('pending steer')
    expect(queue.snapshot('thread').items[0]).toEqual(
      expect.objectContaining({ delivery: 'pendingStart', pausedReason: null })
    )
  })

  it('keeps a startup submission when interruption wins before its user item commits', async () => {
    const queue = await boundQueue()
    queue.route('thread', submission('startup', 'do not lose me'))

    queue.settle('thread', '', 'interrupted')

    expect(queue.snapshot('thread')).toEqual(
      expect.objectContaining({
        pausedReason: 'interrupted',
        startPending: false,
        items: [
          expect.objectContaining({
            delivery: 'queued',
            pausedReason: 'interrupted',
            submission: expect.objectContaining({ clientUserMessageId: 'startup' }),
          }),
        ],
      })
    )
  })

  it('reuses the original client identity when retrying the same input', async () => {
    const queue = await boundQueue()
    const first = submission('first', 'start')
    queue.route('thread', first)
    queue.rejectStart('thread', first.clientUserMessageId)

    expect(queue.snapshot('thread').items[0]).toEqual(
      expect.objectContaining({
        pausedReason: 'sendFailed',
        submission: expect.objectContaining({ clientUserMessageId: 'first' }),
      })
    )
    const retry = queue.retry('thread', 'first')
    expect(retry).toMatchObject({ kind: 'start', submission: { query: first.query } })
    expect(retry?.submission.clientUserMessageId).toBe('first')
  })

  it('exposes Retry on the queue head when the active turn fails before drain', async () => {
    const queue = await boundQueue()
    const active = submission('active', 'active turn')
    queue.route('thread', active)
    queue.observeTurnStarted('thread', 'turn-1', active.clientUserMessageId)
    queue.route('thread', submission('next', 'next queued message'))

    queue.settle('thread', 'turn-1', 'failed')

    expect(queue.snapshot('thread')).toEqual(
      expect.objectContaining({
        pausedReason: 'sendFailed',
        items: [
          expect.objectContaining({
            pausedReason: 'sendFailed',
            submission: expect.objectContaining({ clientUserMessageId: 'next' }),
          }),
        ],
      })
    )
    const retry = queue.retry('thread', 'next')
    expect(retry).toMatchObject({ kind: 'start', submission: { query: 'next queued message' } })
    expect(retry?.submission.clientUserMessageId).toBe('next')
  })

  it('deleting the failed head clears the pause and claims the next exact message', async () => {
    const queue = await boundQueue()
    const failed = submission('failed', 'try this first')
    queue.route('thread', failed)
    queue.route('thread', submission('next', 'keep this separate'))
    queue.rejectStart('thread', failed.clientUserMessageId)

    const next = await queue.deleteForTransport('thread', failed.clientUserMessageId)

    expect(next?.removed.clientUserMessageId).toBe('failed')
    expect(next?.next?.clientUserMessageId).toBe('next')
    expect(queue.snapshot('thread')).toEqual(
      expect.objectContaining({
        pausedReason: null,
        items: [
          expect.objectContaining({
            delivery: 'pendingStart',
            submission: expect.objectContaining({ clientUserMessageId: 'next' }),
          }),
        ],
      })
    )
  })

  it('keeps a queued turn when its staged attachments cannot be discarded', async () => {
    const queue = await boundQueue()
    const active = submission('active', 'already running')
    queue.route('thread', active)
    queue.observeTurnStarted('thread', 'turn-1', active.clientUserMessageId)
    const queued = submission('queued', 'keep until discard succeeds')
    queue.route('thread', queued)
    const failure = new Error('discard failed')

    await expect(
      queue.deleteForTransport('thread', queued.clientUserMessageId, async () => {
        throw failure
      })
    ).rejects.toBe(failure)

    expect(queue.snapshot('thread').items).toEqual([
      expect.objectContaining({
        submission: expect.objectContaining({ clientUserMessageId: 'queued' }),
      }),
    ])
  })

  it('reorders exact messages without altering delivery or ids', async () => {
    const queue = await boundQueue()
    const first = submission('first', 'start')
    queue.route('thread', first)
    queue.resolveStart('thread', first, 'turn-1')
    queue.route('thread', submission('second', 'UI details'))
    queue.route('thread', submission('third', 'Multiple queue support'))

    queue.reorder('thread', ['third', 'second'])

    expect(
      queue
        .snapshot('thread')
        .items.map(({ delivery, submission }) => [submission.clientUserMessageId, delivery])
    ).toEqual([
      ['third', 'queued'],
      ['second', 'queued'],
    ])
  })

  it('uses one actor-global queue-versus-steer preference across threads', async () => {
    const queue = await boundQueue()
    queue.setQueueingPreference('one', 'steer')
    const first = submission('first', 'start')
    queue.route('two', first)
    queue.resolveStart('two', first, 'turn-2')

    expect(queue.route('two', submission('steer', 'act now'))).toEqual(
      expect.objectContaining({ kind: 'steer', turnId: 'turn-2' })
    )
    expect(queue.snapshot('one').queueingPreference).toBe('steer')
    expect(queue.snapshot('two').queueingPreference).toBe('steer')
  })

  it('restores the actor-scoped queue from IndexedDB after refresh', async () => {
    const actorId = crypto.randomUUID()
    const firstWindow = new QueuedFollowUpsStore()
    await firstWindow.bindActor(actorId)
    firstWindow.observeTurnStarted('thread', 'turn-1')
    await firstWindow.routeForTransport('thread', {
      ...submission('persisted', 'survive refresh'),
      financialMissionIntent: {
        mode: 'required',
        sourceId: 'cash-safety-45-days',
      },
    })
    await firstWindow.setQueueingPreferenceForMutation('thread', 'steer')

    const refreshedWindow = new QueuedFollowUpsStore()
    await refreshedWindow.bindActor(actorId)

    expect(refreshedWindow.snapshot('thread').items).toEqual([
      expect.objectContaining({
        submission: expect.objectContaining({
          clientUserMessageId: 'persisted',
          financialMissionIntent: {
            mode: 'required',
            sourceId: 'cash-safety-45-days',
          },
        }),
      }),
    ])
    expect(refreshedWindow.snapshot('thread').queueingPreference).toBe('steer')
    firstWindow.dispose()
    refreshedWindow.dispose()
  })

  it('broadcasts a revisioned queue snapshot to another window', async () => {
    const actorId = crypto.randomUUID()
    const owner = new QueuedFollowUpsStore()
    const follower = new QueuedFollowUpsStore()
    await owner.bindActor(actorId)
    await follower.bindActor(actorId)

    owner.observeTurnStarted('thread', 'turn-1')
    await owner.routeForTransport('thread', submission('shared', 'sync between windows'))
    await owner.setQueueingPreferenceForMutation('thread', 'steer')

    expect(follower.snapshot('thread').items).toEqual([
      expect.objectContaining({
        submission: expect.objectContaining({ clientUserMessageId: 'shared' }),
      }),
    ])
    expect(follower.snapshot('thread').queueingPreference).toBe('steer')
    owner.dispose()
    follower.dispose()
  })

  it('allows only one window to claim the next queued turn after terminal', async () => {
    const actorId = crypto.randomUUID()
    const firstWindow = new QueuedFollowUpsStore()
    const secondWindow = new QueuedFollowUpsStore()
    await firstWindow.bindActor(actorId)
    await secondWindow.bindActor(actorId)
    firstWindow.observeTurnStarted('thread', 'active-turn')
    secondWindow.observeTurnStarted('thread', 'active-turn')
    await firstWindow.routeForTransport('thread', submission('next', 'send exactly once'))

    const firstClaim = await firstWindow.settleForTransport('thread', 'active-turn', 'completed')
    const secondClaim = await secondWindow.settleForTransport('thread', 'active-turn', 'completed')

    expect([firstClaim?.next?.clientUserMessageId, secondClaim?.next?.clientUserMessageId]).toEqual(
      ['next', undefined]
    )
    firstWindow.dispose()
    secondWindow.dispose()
  })

  it('claims a forwarded input only once while its start or steer is in flight', async () => {
    const queue = await boundQueue()
    const first = submission('first', 'original')
    expect(queue.route('thread', first).kind).toBe('start')
    expect(queue.route('thread', first).kind).toBe('queued')
    expect(queue.snapshot('thread').items).toEqual([])
    queue.observeTurnStarted('thread', 'active', 'first')
    queue.setQueueingPreference('thread', 'steer')
    const next = submission('next', 'follow-up')
    expect(queue.route('thread', next).kind).toBe('steer')
    expect(queue.route('thread', next).kind).toBe('queued')
    expect(queue.snapshot('thread').pendingSteers).toBe(1)
    queue.resolveSteer('thread', 'next')
    expect(queue.claimQueuedSteer('thread', 'next')).toBeNull()
  })

  it('recovers queued input once from the active tip after replaying unrelated terminals', async () => {
    const queue = await boundQueue()
    queue.observeTurnStarted('thread', 'current')
    const next = submission('next', 'send after the active turn')
    queue.route('thread', next)
    queue.observeTurnStarted('thread', 'earlier', 'past-input', true)
    expect(await queue.settleForTransport('thread', 'earlier', 'interrupted', true)).toEqual({ next: null })
    expect(queue.snapshot('thread')).toMatchObject({ activeTurnId: 'current', pausedReason: null })
    expect(await queue.settleForTransport('thread', 'current', 'completed', true)).toEqual({ next: null })
    expect(queue.snapshot('thread').startPending).toBe(false)
    queue.reconcileActiveTurn('thread', null)
    expect(await queue.recoverAfterReplayForTransport('thread')).toMatchObject({
      kind: 'start', submission: { clientUserMessageId: 'next' },
    })
  })

  it('pauses an unconfirmed pending start when replay has not found its receipt', async () => {
    const queue = await boundQueue()
    const pending = submission('pending-start', 'recover after owner crash')
    queue.route('thread', pending)

    expect(queue.recoverAfterReplay('thread')).toBeNull()
    expect(queue.snapshot('thread').pausedReason).toBe('sendFailed')

    queue.observeTurnStarted('thread', 'turn-1', pending.clientUserMessageId)
    expect(queue.recoverAfterReplay('thread')).toBeNull()
  })

  it('pauses an unconfirmed steer instead of repeating it against a replayed active turn', async () => {
    const queue = await boundQueue()
    const first = submission('first', 'active')
    queue.route('thread', first)
    queue.observeTurnStarted('thread', 'turn-1', first.clientUserMessageId)
    queue.setQueueingPreference('thread', 'steer')
    const pending = submission('pending-steer', 'recover steer after owner crash')
    queue.route('thread', pending)

    expect(queue.recoverAfterReplay('thread')).toBeNull()
    expect(queue.snapshot('thread').pausedReason).toBe('sendFailed')

    queue.observeTurnStarted('thread', 'turn-1', pending.clientUserMessageId)
    expect(queue.recoverAfterReplay('thread')).toBeNull()
  })
})
