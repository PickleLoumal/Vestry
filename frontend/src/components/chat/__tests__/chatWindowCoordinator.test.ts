import { waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { ChatWindowCoordinator } from '../chatWindowCoordinator'

describe('ChatWindowCoordinator', () => {
  it('preserves a pre-admission rejection code in a follower reply', async () => {
    const owner = new ChatWindowCoordinator()
    const follower = new ChatWindowCoordinator()
    await owner.bindActor('actor-rejection')
    await follower.bindActor('actor-rejection')
    owner.setIntentHandler(async () => {
      throw Object.assign(new Error('Request queue is full'), { code: 'CHAT_REQUEST_QUEUE_FULL' })
    })
    await owner.ensureThreadRole('thread-rejection')
    await follower.ensureThreadRole('thread-rejection')
    await expect(follower.requestIntent('thread-rejection', { kind: 'submit', payload: {} }))
      .rejects.toMatchObject({ message: 'Request queue is full', code: 'CHAT_REQUEST_QUEUE_FULL' })
    owner.dispose()
    follower.dispose()
  })
  it('does not serialize a permission decision behind an older-history read', async () => {
    const owner = new ChatWindowCoordinator()
    const follower = new ChatWindowCoordinator()
    await owner.bindActor('actor-history-read')
    await follower.bindActor('actor-history-read')
    let finishHistory!: () => void
    let beganHistory!: () => void
    const began = new Promise<void>((resolve) => { beganHistory = resolve })
    owner.setIntentHandler(async (_threadId, intent) => {
      if (intent.kind === 'history-page') {
        beganHistory()
        await new Promise<void>((resolve) => { finishHistory = resolve })
        return 'history'
      }
      return 'permission-resolved'
    })
    await owner.ensureThreadRole('thread-history-read')
    await follower.ensureThreadRole('thread-history-read')
    const history = follower.requestIntent('thread-history-read', { kind: 'history-page', payload: { beforeSequence: 50 } })
    await began
    await expect(follower.requestIntent('thread-history-read', { kind: 'tool-permission', payload: {} })).resolves.toBe('permission-resolved')
    finishHistory()
    await expect(history).resolves.toBe('history')
    owner.dispose()
    follower.dispose()
  })

  it('forwards forced recovery to the elected owner snapshot provider', async () => {
    const owner = new ChatWindowCoordinator()
    const follower = new ChatWindowCoordinator()
    await owner.bindActor('actor-recovery')
    await follower.bindActor('actor-recovery')
    const provide = vi.fn(async (_threadId: string, forceReplay?: boolean) => ({ repaired: forceReplay === true }))
    owner.setSnapshotProvider(provide)
    expect(await owner.ensureThreadRole('thread-recovery')).toBe('owner')
    expect(await follower.ensureThreadRole('thread-recovery')).toBe('follower')
    await expect(follower.requestThreadSnapshot('thread-recovery', { forceReplay: true })).resolves.toEqual({ repaired: true })
    expect(provide).toHaveBeenCalledWith('thread-recovery', true)
    expect(follower.isOwner('thread-recovery')).toBe(false)
    owner.dispose()
    follower.dispose()
  })

  it('elects a follower only after the previous owner Web Lock is released', async () => {
    const first = new ChatWindowCoordinator()
    const second = new ChatWindowCoordinator()
    await first.bindActor('actor-1')
    await second.bindActor('actor-1')

    expect(await first.ensureThreadRole('thread-1')).toBe('owner')
    expect(await second.ensureThreadRole('thread-1')).toBe('follower')

    await first.releaseThread('thread-1')
    await waitFor(() => expect(second.isOwner('thread-1')).toBe(true))

    first.dispose()
    second.dispose()
  })

  it('retries a forwarded intent in the new owner after the old owner releases mid-flight', async () => {
    const first = new ChatWindowCoordinator()
    const second = new ChatWindowCoordinator()
    await first.bindActor('actor-1')
    await second.bindActor('actor-1')
    let markReceived = () => undefined
    const received = new Promise<void>((resolve) => {
      markReceived = resolve
    })
    first.setIntentHandler(async () => {
      markReceived()
      return new Promise<never>(() => undefined)
    })
    second.setIntentHandler(async () => 'recovered-by-new-owner')

    expect(await first.ensureThreadRole('thread-1')).toBe('owner')
    expect(await second.ensureThreadRole('thread-1')).toBe('follower')
    const result = second.requestIntent<string>('thread-1', { kind: 'submit', payload: {} })
    await received

    await first.releaseThread('thread-1')

    await expect(result).resolves.toBe('recovered-by-new-owner')
    expect(second.isOwner('thread-1')).toBe(true)
    first.dispose()
    second.dispose()
  })

  it('forwards a critical follower intent without re-running owner election', async () => {
    const owner = new ChatWindowCoordinator()
    const follower = new ChatWindowCoordinator()
    await owner.bindActor('actor-1')
    await follower.bindActor('actor-1')
    owner.setIntentHandler(async () => 'steered')

    expect(await owner.ensureThreadRole('thread-1')).toBe('owner')
    expect(await follower.ensureThreadRole('thread-1')).toBe('follower')
    const requestLock = vi.spyOn(navigator.locks, 'request')
    const electionCount = requestLock.mock.calls.length

    await expect(
      follower.requestIntent<string>('thread-1', {
        kind: 'steer-queued',
        payload: { clientUserMessageId: 'queued-1' },
      })
    ).resolves.toBe('steered')
    expect(requestLock).toHaveBeenCalledTimes(electionCount)

    requestLock.mockRestore()
    owner.dispose()
    follower.dispose()
  })
})

it('can bind the same actor again while effect cleanup is settling', async () => {
  const coordinator = new ChatWindowCoordinator()
  await coordinator.bindActor('actor-remount')
  coordinator.dispose()
  await coordinator.bindActor('actor-remount')
  await Promise.resolve()
  await expect(coordinator.ensureThreadRole('remount-thread')).resolves.toBe('owner')
  coordinator.dispose()
})


it('ends forwarded operations at actor rebinding instead of replaying them as the new actor', async () => {
  const owner = new ChatWindowCoordinator()
  const follower = new ChatWindowCoordinator()
  await owner.bindActor('actor-a')
  await follower.bindActor('actor-a')
  let finish: () => void = () => undefined
  let received: () => void = () => undefined
  const began = new Promise<void>((resolve) => { received = resolve })
  owner.setIntentHandler(async () => {
    received()
    await new Promise<void>((resolve) => { finish = resolve })
    return 'actor-a-result'
  })
  const newActorHandler = vi.fn(async () => 'actor-b-result')
  follower.setIntentHandler(newActorHandler)
  await owner.ensureThreadRole('thread-a')
  await follower.ensureThreadRole('thread-a')
  const pending = follower.requestIntent('thread-a', { kind: 'submit', payload: {} })
  const rejected = expect(pending).rejects.toThrow('binding changed')
  await began
  await follower.bindActor('actor-b')
  await rejected
  expect(newActorHandler).not.toHaveBeenCalled()
  finish()
  owner.dispose()
  follower.dispose()
})

it('does not publish results from the previous actor onto the new actor channel', async () => {
  const owner = new ChatWindowCoordinator()
  const follower = new ChatWindowCoordinator()
  await owner.bindActor('actor-a')
  await follower.bindActor('actor-a')
  let finish: () => void = () => undefined
  let received: () => void = () => undefined
  const began = new Promise<void>((resolve) => { received = resolve })
  owner.setIntentHandler(async () => {
    received()
    await new Promise<void>((resolve) => { finish = resolve })
    return 'private-old-result'
  })
  await owner.ensureThreadRole('thread-a')
  await follower.ensureThreadRole('thread-a')
  const pending = follower.requestIntent('thread-a', { kind: 'submit', payload: {} }).catch(() => undefined)
  await began
  await follower.bindActor('actor-b')
  await owner.bindActor('actor-b')
  const post = vi.spyOn(BroadcastChannel.prototype, 'postMessage')
  finish()
  await pending
  await Promise.resolve()
  await Promise.resolve()
  expect(post.mock.calls.some(([value]) => value.result === 'private-old-result')).toBe(false)
  post.mockRestore()
  owner.dispose()
  follower.dispose()
})


it('rejects an old owner snapshot that completes after actor rebinding', async () => {
  const owner = new ChatWindowCoordinator()
  await owner.bindActor('actor-a')
  await owner.ensureThreadRole('thread-a')
  let finish: () => void = () => undefined
  let started: () => void = () => undefined
  const began = new Promise<void>((resolve) => { started = resolve })
  owner.setSnapshotProvider(async () => {
    started()
    await new Promise<void>((resolve) => { finish = resolve })
    return 'old-snapshot'
  })
  const pending = owner.requestThreadSnapshot('thread-a')
  const rejected = expect(pending).rejects.toThrow('binding changed')
  await began
  await owner.bindActor('actor-b')
  finish()
  await rejected
  owner.dispose()
})
