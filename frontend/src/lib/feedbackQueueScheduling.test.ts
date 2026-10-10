import { setImmediate } from 'node:timers'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { listQueuedFeedback, startBetaFeedbackQueue, submitBetaFeedback } from './betaFeedback'
import { FeedbackDeliveryError } from './telemetry'

const sendFeedback = vi.hoisted(() => vi.fn())
vi.mock('@/lib/telemetry', async (original) => ({
  ...(await original<typeof import('./telemetry')>()),
  captureTelemetryEvent: vi.fn(),
  sendTelemetryFeedback: sendFeedback,
}))
const submission = {
  ownerId: 'user-a',
  message: 'Synthetic queued feedback',
  category: 'bug' as const,
  source: 'settings' as const,
  includeDiagnostics: false,
}
let stop: (() => void) | undefined
// IndexedDB completes on event-loop turns independently of the retry clock.
async function settleStorage() {
  for (let index = 0; index < 15; index++)
    await new Promise<void>((resolve) => setImmediate(resolve))
}
beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] })
  sendFeedback.mockReset()
})
afterEach(async () => {
  stop?.()
  stop = undefined
  await settleStorage()
  vi.useRealTimers()
})

it('does not poll an empty queue and wakes when feedback is enqueued', async () => {
  stop = startBetaFeedbackQueue('user-a')
  await settleStorage()
  expect(vi.getTimerCount()).toBe(0)
  const open = vi.spyOn(indexedDB, 'open')
  await vi.advanceTimersByTimeAsync(60 * 60 * 1000)
  expect(open).not.toHaveBeenCalled()
  sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError()).mockResolvedValue('sent')
  const receipt = await submitBetaFeedback(submission)
  expect(receipt.state).toBe('queued_offline')
  await settleStorage()
  expect(vi.getTimerCount()).toBe(1)
  await vi.advanceTimersByTimeAsync(29_999)
  expect(sendFeedback).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(1)
  await settleStorage()
  expect(sendFeedback).toHaveBeenCalledTimes(2)
  expect(await listQueuedFeedback('user-a')).toEqual([])
  expect(vi.getTimerCount()).toBe(0)
})

it('schedules persisted retries at their backoff deadline without a polling interval', async () => {
  sendFeedback
    .mockRejectedValueOnce(new FeedbackDeliveryError())
    .mockRejectedValueOnce(new FeedbackDeliveryError(500))
    .mockResolvedValue('sent')
  await submitBetaFeedback(submission)
  stop = startBetaFeedbackQueue('user-a')
  await settleStorage()
  await vi.advanceTimersByTimeAsync(30_000)
  await settleStorage()
  expect(sendFeedback).toHaveBeenCalledTimes(2)
  await vi.advanceTimersByTimeAsync(59_999)
  expect(sendFeedback).toHaveBeenCalledTimes(2)
  await vi.advanceTimersByTimeAsync(1)
  await settleStorage()
  expect(sendFeedback).toHaveBeenCalledTimes(3)
  expect(vi.getTimerCount()).toBe(0)
})

it('expires another account’s queued feedback without sending it while logged out', async () => {
  sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError())
  await submitBetaFeedback(submission)
  stop = startBetaFeedbackQueue()
  await settleStorage()
  expect(vi.getTimerCount()).toBe(1)
  await vi.advanceTimersByTimeAsync(7 * 24 * 60 * 60 * 1000)
  await settleStorage()
  expect(sendFeedback).toHaveBeenCalledTimes(1)
  expect(await listQueuedFeedback('user-a')).toEqual([])
  expect(vi.getTimerCount()).toBe(0)
})

it('stops retrying after disposal and does not respond to reconnect events', async () => {
  sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError()).mockResolvedValue('sent')
  await submitBetaFeedback(submission)
  stop = startBetaFeedbackQueue('user-a')
  await settleStorage()
  stop()
  await vi.advanceTimersByTimeAsync(60_000)
  window.dispatchEvent(new Event('online'))
  await settleStorage()
  expect(sendFeedback).toHaveBeenCalledTimes(1)
  expect(await listQueuedFeedback('user-a')).toHaveLength(1)
  expect(vi.getTimerCount()).toBe(0)
})
