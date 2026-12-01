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

  it.each(['legacy', 'previous'])('removes unreviewed diagnostics on disk and delivers %s feedback only for its owner', async format => {
    const createdAt = new Date().toISOString()
    const id = '00000000000040008000000000000099'
    await new Promise<void>((resolve, reject) => {
      const request = indexedDB.open('vestry-beta-feedback', 1)
      request.onupgradeneeded = () => request.result.createObjectStore('outbox', { keyPath: 'id' })
      request.onsuccess = () => {
        const db = request.result
        const tx = db.transaction('outbox', 'readwrite')
        tx.objectStore('outbox').put({
          id: '00000000-0000-4000-8000-000000000099', ownerId: 'user-a',
          payload: {
            ...(format === 'previous' ? { id, ownerId: 'user-a' } : {}),
            message: 'Queued before upgrade', category: 'bug', source: 'settings', reasons: ['incorrect'],
            diagnostics: { data: 'PRIVATE_DIAGNOSTIC' }, context: { session_id: 'PRIVATE_SESSION' },
          },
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
    const persisted = await new Promise<unknown[]>((resolve, reject) => {
      const open = indexedDB.open('vestry-beta-feedback', 1)
      open.onsuccess = () => {
        const db = open.result
        const rows = db.transaction('outbox').objectStore('outbox').getAll()
        rows.onsuccess = () => { db.close(); resolve(rows.result) }
        rows.onerror = () => { db.close(); reject(rows.error) }
      }
      open.onerror = () => reject(open.error)
    })
    expect(persisted).toMatchObject([{ reviewed: true, payload: { message: 'Queued before upgrade', diagnostics: null } }])
    expect(JSON.stringify(persisted)).not.toContain('PRIVATE_')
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
      diagnostics: null,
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

  it('snapshots the submitting account error link before awaiting desktop diagnostics', async () => {
    const telemetry = await import('./telemetry')
    const lastEvent = vi.spyOn(telemetry, 'getLastSentryEventId').mockReturnValue('account-a-event')
    let release!: () => void
    const wait = new Promise<void>(resolve => { release = resolve })
    vi.stubGlobal('vestryDesktop', {
      getAppInfo: async () => { await wait; return {} },
      getBackendStatus: async () => null,
    })
    try {
      const { submitBetaFeedback } = await import('./betaFeedback')
      sendFeedback.mockResolvedValue('sent')
      const pending = (await import('./betaFeedback')).buildFeedbackDiagnostics()
      lastEvent.mockReturnValue('account-b-event')
      release()
      await submitBetaFeedback({ category: 'bug', source: 'settings', message: 'A', diagnostics: await pending, ownerId: 'user-a' })
      expect(sendFeedback).toHaveBeenCalledWith(expect.objectContaining({
        ownerId: 'user-a', diagnostics: expect.objectContaining({ sentry_event_id: 'account-a-event' }),
      }))
    } finally {
      lastEvent.mockRestore()
      vi.unstubAllGlobals()
    }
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
      diagnostics: { schema_version: 1 },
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
        diagnostics: null,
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
      diagnostics: null,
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

  it('shows the sender a rate-limited submission without automatic replay', async () => {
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
      diagnostics: null,
      ownerId: 'user-a',
    })
    vi.setSystemTime(new Date('2026-07-16T10:01:00Z'))
    sendFeedback.mockRejectedValueOnce(new FeedbackDeliveryError(429))

    await flushBetaFeedbackQueue('user-a')

    expect(await listQueuedFeedback('user-a')).toEqual([
      expect.objectContaining({ state: 'failed', lastErrorCode: 'http_429' }),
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
      diagnostics: { schema_version: 1 },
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
      diagnostics: null,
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
      diagnostics: null,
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
      diagnostics: null,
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

  it('two renderer windows share one delivery claim and a disposed owner leaves the next item queued', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    const first = await import('./betaFeedback')
    const submission = { category: 'bug' as const, source: 'settings' as const, message: 'example', diagnostics: null, ownerId: 'user-a' }
    sendFeedback.mockRejectedValue(new FeedbackDeliveryError())
    randomUUID.mockReturnValueOnce('00000000-0000-4000-8000-000000000010').mockReturnValueOnce('00000000-0000-4000-8000-000000000020')
    await first.submitBetaFeedback(submission)
    await first.submitBetaFeedback(submission)
    vi.setSystemTime(Date.now() + 31_000)

    const locks = new Map<string, Promise<void>>()
    Object.defineProperty(navigator, 'locks', { configurable: true, value: {
      request(name: string, task: () => Promise<void>) {
        const result = (locks.get(name) ?? Promise.resolve()).then(task)
        locks.set(name, result.catch(() => undefined))
        return result
      },
    } })
    try {
      vi.resetModules()
      const second = await import('./betaFeedback')
      let active = true
      sendFeedback.mockReset().mockImplementation(async payload => {
        active = false
        return payload.id
      })
      await Promise.all([
        first.flushBetaFeedbackQueue('user-a', () => active),
        second.flushBetaFeedbackQueue('user-a', () => active),
      ])
      expect(sendFeedback).toHaveBeenCalledTimes(1)
      expect(await first.listQueuedFeedback('user-a')).toHaveLength(1)
      await Promise.all([first.flushBetaFeedbackQueue('user-a'), second.flushBetaFeedbackQueue('user-a')])
      expect(sendFeedback).toHaveBeenCalledTimes(2)
      expect(sendFeedback.mock.calls[1][0].id).not.toBe(sendFeedback.mock.calls[0][0].id)
      expect(await first.listQueuedFeedback('user-a')).toEqual([])
    } finally {
      Reflect.deleteProperty(navigator, 'locks')
    }
  })
})
