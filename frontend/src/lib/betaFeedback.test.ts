import 'fake-indexeddb/auto'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FeedbackDeliveryError } from './telemetry'

const sendFeedback = vi.hoisted(() => vi.fn())
const randomUUID = vi.hoisted(() => vi.fn())

vi.mock('@/lib/telemetry', async (original) => ({
  ...(await original<typeof import('./telemetry')>()),
  captureTelemetryEvent: vi.fn(),
  sendTelemetryFeedback: sendFeedback,
  getInstallationId: () => '00000000-0000-4000-8000-000000000001',
  getLastSentryEventId: () => null,
  getRecentTelemetryEvents: () => [],
}))

describe('beta feedback outbox', () => {
  beforeEach(async () => {
    sendFeedback.mockReset()
    randomUUID.mockReset()
    randomUUID.mockReturnValue('00000000-0000-4000-8000-000000000002')
    vi.stubGlobal('crypto', { randomUUID })
    await new Promise<void>((resolve, reject) => {
      const request = indexedDB.deleteDatabase('vestry-beta-feedback')
      request.onsuccess = () => resolve()
      request.onerror = () => reject(request.error)
      request.onblocked = () => reject(new Error('Feedback test database is blocked'))
    })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('retains and delivers a legacy outbox item only for its original owner', async () => {
    const createdAt = new Date().toISOString()
    await new Promise<void>((resolve, reject) => {
      const request = indexedDB.open('vestry-beta-feedback', 1)
      request.onupgradeneeded = () => request.result.createObjectStore('outbox', { keyPath: 'id' })
      request.onsuccess = () => {
        const db = request.result
        const tx = db.transaction('outbox', 'readwrite')
        tx.objectStore('outbox').put({
          id: '00000000-0000-4000-8000-000000000099', ownerId: 'user-a',
          payload: { message: 'Queued before upgrade', category: 'bug', source: 'settings', reasons: ['incorrect'], diagnostics: null, context: { session_id: 'private-session' } },
          createdAt, expiresAt: new Date(Date.now() + 60_000).toISOString(), attempts: 0,
          nextAttemptAt: createdAt, state: 'pending',
        })
        tx.oncomplete = () => { db.close(); resolve() }
        tx.onerror = () => reject(tx.error)
      }
      request.onerror = () => reject(request.error)
    })
    const { flushBetaFeedbackQueue, listQueuedFeedback } = await import('./betaFeedback')
    await flushBetaFeedbackQueue('user-b')
    expect(sendFeedback).not.toHaveBeenCalled()
    expect(await listQueuedFeedback('user-a')).toHaveLength(1)
    sendFeedback.mockResolvedValueOnce('00000000000040008000000000000099')
    await flushBetaFeedbackQueue('user-a')
    expect(sendFeedback).toHaveBeenCalledWith({ id: '00000000000040008000000000000099', ownerId: 'user-a', message: 'Queued before upgrade', category: 'bug', source: 'settings', reasons: ['incorrect'], diagnostics: null, context: undefined })
    expect(await listQueuedFeedback('user-a')).toEqual([])
  })

  it('queues a submission when Sentry is unreachable', async () => {
    sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError())
    const { listQueuedFeedback, submitBetaFeedback } = await import('./betaFeedback')

    const receipt = await submitBetaFeedback({
      category: 'bug',
      source: 'settings',
      message: 'The import stopped before completion.',
      includeDiagnostics: false,
      ownerId: 'user-a',
    })

    expect(receipt.state).toBe('queued_offline')
    expect(await listQueuedFeedback('user-a')).toEqual([
      expect.objectContaining({
        id: '00000000000040008000000000000002',
        attempts: 0,
      }),
    ])
  })

  it('preserves the exact failed tool and feedback ID across Sentry retries', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-09-28T10:00:00Z'))
    const { submitBetaFeedback, flushBetaFeedbackQueue } = await import('./betaFeedback')
    sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError())
    await submitBetaFeedback({
      category: 'bug',
      source: 'settings',
      message: 'Tool failed.',
      includeDiagnostics: true,
      ownerId: 'user-a',
      context: { sessionId: 'session-1', callId: 'call-1', toolName: 'analysis_exec' },
    })
    expect(sendFeedback).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'Tool failed.',
        id: '00000000000040008000000000000002',
        context: expect.objectContaining({
          session_id: 'session-1',
          call_id: 'call-1',
          tool_name: 'analysis_exec',
        }),
      })
    )
    vi.setSystemTime(new Date('2026-09-28T10:01:00Z'))
    sendFeedback.mockResolvedValueOnce('00000000000040008000000000000002')
    await flushBetaFeedbackQueue('user-a')
    expect(sendFeedback).toHaveBeenCalledTimes(2)
    expect(sendFeedback.mock.calls[1]).toEqual(sendFeedback.mock.calls[0])
  })

  it('surfaces a permanent Sentry response instead of mislabeling it as offline', async () => {
    sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError(400))
    const { listQueuedFeedback, submitBetaFeedback } = await import('./betaFeedback')

    await expect(
      submitBetaFeedback({
        category: 'bug',
        source: 'settings',
        message: 'The import stopped before completion.',
        includeDiagnostics: false,
        ownerId: 'user-a',
      })
    ).rejects.toThrow('400')
    expect(await listQueuedFeedback('user-a')).toEqual([])
  })

  it('marks a permanently rejected queued item and continues with later items', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-07-16T10:00:00Z'))
    randomUUID
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000011')
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000012')
    sendFeedback
      .mockRejectedValueOnce(new FeedbackDeliveryError())
      .mockRejectedValueOnce(new FeedbackDeliveryError())
    const { flushBetaFeedbackQueue, listQueuedFeedback, submitBetaFeedback } = await import(
      './betaFeedback'
    )
    const submission = {
      category: 'bug' as const,
      source: 'settings' as const,
      message: 'The import stopped before completion.',
      includeDiagnostics: false,
      ownerId: 'user-a',
    }
    await submitBetaFeedback(submission)
    await submitBetaFeedback(submission)
    vi.setSystemTime(new Date('2026-07-16T10:01:00Z'))
    sendFeedback
      .mockRejectedValueOnce(new FeedbackDeliveryError(400))
      .mockResolvedValueOnce('00000000000040008000000000000002')

    await flushBetaFeedbackQueue('user-a')

    expect(await listQueuedFeedback('user-a')).toEqual([
      expect.objectContaining({
        id: '00000000000040008000000000000011',
        state: 'failed',
        lastErrorCode: 'http_400',
      }),
    ])
  })

  it('keeps queued feedback pending when Sentry rate limits delivery', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-07-16T10:00:00Z'))
    sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError())
    const { flushBetaFeedbackQueue, listQueuedFeedback, submitBetaFeedback } = await import(
      './betaFeedback'
    )
    await submitBetaFeedback({
      category: 'bug',
      source: 'settings',
      message: 'The import stopped before completion.',
      includeDiagnostics: false,
      ownerId: 'user-a',
    })
    vi.setSystemTime(new Date('2026-07-16T10:01:00Z'))
    sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError(429))

    await flushBetaFeedbackQueue('user-a')

    expect(await listQueuedFeedback('user-a')).toEqual([
      expect.objectContaining({ state: 'pending', attempts: 1 }),
    ])
  })

  it('links detailed thumbs-down feedback to the originating chat response', async () => {
    sendFeedback.mockResolvedValueOnce('00000000000040008000000000000002')
    const { submitBetaFeedback } = await import('./betaFeedback')

    await submitBetaFeedback({
      category: 'ai_response',
      source: 'thumbs_down',
      reasons: ['incorrect', 'missing_context'],
      message: 'The cited balance is wrong.',
      includeDiagnostics: true,
      ownerId: 'user-a',
      context: {
        sessionId: 'session-123',
        interactionId: 'interaction-456',
        messageId: 'message-789',
      },
    })

    expect(sendFeedback).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'The cited balance is wrong.',
        reasons: ['incorrect', 'missing_context'],
        context: {
          session_id: 'session-123',
          interaction_id: 'interaction-456',
          message_id: 'message-789',
        },
      })
    )
  })

  it('never retains more than twenty offline submissions', async () => {
    let sequence = 0
    randomUUID.mockImplementation(() => {
      sequence += 1
      return `00000000-0000-4000-8000-${String(sequence).padStart(12, '0')}`
    })
    sendFeedback.mockRejectedValue(new FeedbackDeliveryError())
    const { listQueuedFeedback, submitBetaFeedback } = await import('./betaFeedback')
    const submission = {
      category: 'bug' as const,
      source: 'settings' as const,
      message: 'The import stopped before completion.',
      includeDiagnostics: false,
      ownerId: 'user-a',
    }

    await Promise.all(Array.from({ length: 20 }, () => submitBetaFeedback(submission)))
    await expect(submitBetaFeedback(submission)).rejects.toThrow('outbox is full')

    expect(await listQueuedFeedback('user-a')).toHaveLength(20)
  })

  it("never submits one user's queued feedback under another user", async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-07-16T10:00:00Z'))
    sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError())
    const { flushBetaFeedbackQueue, listQueuedFeedback, submitBetaFeedback } = await import(
      './betaFeedback'
    )
    await submitBetaFeedback({
      category: 'bug',
      source: 'settings',
      message: 'Private feedback from user A.',
      includeDiagnostics: false,
      ownerId: 'user-a',
    })
    vi.setSystemTime(new Date('2026-07-16T10:01:00Z'))
    sendFeedback.mockClear()

    await flushBetaFeedbackQueue('user-b')

    expect(sendFeedback).not.toHaveBeenCalled()
    expect(await listQueuedFeedback('user-a')).toHaveLength(1)
  })

  it('deletes expired feedback without requiring an authenticated owner', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-07-16T10:00:00Z'))
    sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError())
    const { pruneExpiredBetaFeedbackQueue, submitBetaFeedback } = await import('./betaFeedback')
    await submitBetaFeedback({
      category: 'bug',
      source: 'settings',
      message: 'This local body must expire.',
      includeDiagnostics: false,
      ownerId: 'user-a',
    })
    vi.setSystemTime(new Date('2026-07-24T10:00:00Z'))

    await pruneExpiredBetaFeedbackQueue()

    const count = await new Promise<number>((resolve, reject) => {
      const open = indexedDB.open('vestry-beta-feedback', 1)
      open.onsuccess = () => {
        const db = open.result
        const request = db.transaction('outbox', 'readonly').objectStore('outbox').count()
        request.onsuccess = () => {
          db.close()
          resolve(request.result)
        }
        request.onerror = () => reject(request.error)
      }
      open.onerror = () => reject(open.error)
    })
    expect(count).toBe(0)
  })
})
