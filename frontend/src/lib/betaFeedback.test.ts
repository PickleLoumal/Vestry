import 'fake-indexeddb/auto'
import { FunctionsHttpError } from '@supabase/supabase-js'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const invoke = vi.hoisted(() => vi.fn())
const randomUUID = vi.hoisted(() => vi.fn())

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseClient: () => ({ functions: { invoke } }),
}))

vi.mock('@/lib/telemetry', () => ({
  captureTelemetryEvent: vi.fn(),
  getInstallationId: () => '00000000-0000-4000-8000-000000000001',
  getLastSentryEventId: () => null,
  getRecentTelemetryEvents: () => [],
}))

describe('beta feedback outbox', () => {
  beforeEach(async () => {
    invoke.mockReset()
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

  it('queues a submission when Supabase is unreachable', async () => {
    invoke.mockRejectedValueOnce(new TypeError('offline'))
    const { listQueuedFeedback, submitBetaFeedback } = await import('./betaFeedback')

    const receipt = await submitBetaFeedback({
      category: 'bug',
      source: 'settings',
      message: 'The import stopped before completion.',
      allowContact: false,
      includeDiagnostics: false,
      ownerId: 'user-a',
    })

    expect(receipt.state).toBe('queued_offline')
    expect(await listQueuedFeedback('user-a')).toEqual([
      expect.objectContaining({
        id: '00000000-0000-4000-8000-000000000002',
        attempts: 0,
      }),
    ])
  })

  it('surfaces a permanent function response instead of mislabeling it as offline', async () => {
    invoke.mockResolvedValueOnce({
      data: null,
      error: new FunctionsHttpError(new Response('Invalid feedback', { status: 400 })),
    })
    const { listQueuedFeedback, submitBetaFeedback } = await import('./betaFeedback')

    await expect(
      submitBetaFeedback({
        category: 'bug',
        source: 'settings',
        message: 'The import stopped before completion.',
        allowContact: false,
        includeDiagnostics: false,
        ownerId: 'user-a',
      })
    ).rejects.toThrow('non-2xx')
    expect(await listQueuedFeedback('user-a')).toEqual([])
  })

  it('does not queue a malformed successful response', async () => {
    invoke.mockResolvedValueOnce({ data: null, error: null })
    const { listQueuedFeedback, submitBetaFeedback } = await import('./betaFeedback')

    await expect(
      submitBetaFeedback({
        category: 'bug',
        source: 'settings',
        message: 'The import stopped before completion.',
        allowContact: false,
        includeDiagnostics: false,
        ownerId: 'user-a',
      })
    ).rejects.toThrow('invalid receipt')
    expect(await listQueuedFeedback('user-a')).toEqual([])
  })

  it('marks a permanently rejected queued item and continues with later items', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-07-16T10:00:00Z'))
    randomUUID
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000011')
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000012')
    invoke
      .mockRejectedValueOnce(new TypeError('offline'))
      .mockRejectedValueOnce(new TypeError('offline'))
    const { flushBetaFeedbackQueue, listQueuedFeedback, submitBetaFeedback } = await import(
      './betaFeedback'
    )
    const submission = {
      category: 'bug' as const,
      source: 'settings' as const,
      message: 'The import stopped before completion.',
      allowContact: false,
      includeDiagnostics: false,
      ownerId: 'user-a',
    }
    await submitBetaFeedback(submission)
    await submitBetaFeedback(submission)
    vi.setSystemTime(new Date('2026-07-16T10:01:00Z'))
    invoke
      .mockResolvedValueOnce({
        data: null,
        error: new FunctionsHttpError(new Response('Invalid feedback', { status: 400 })),
      })
      .mockResolvedValueOnce({
        data: {
          id: 'server-id',
          shortId: 'SERVER',
          state: 'received',
          createdAt: '2026-07-16T10:01:00Z',
        },
        error: null,
      })

    await flushBetaFeedbackQueue('user-a')

    expect(await listQueuedFeedback('user-a')).toEqual([
      expect.objectContaining({
        id: '00000000-0000-4000-8000-000000000011',
        state: 'failed',
        lastErrorCode: 'http_400',
      }),
    ])
  })

  it('keeps queued feedback pending when authentication can be refreshed', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-07-16T10:00:00Z'))
    invoke.mockRejectedValueOnce(new TypeError('offline'))
    const { flushBetaFeedbackQueue, listQueuedFeedback, submitBetaFeedback } = await import(
      './betaFeedback'
    )
    await submitBetaFeedback({
      category: 'bug',
      source: 'settings',
      message: 'The import stopped before completion.',
      allowContact: false,
      includeDiagnostics: false,
      ownerId: 'user-a',
    })
    vi.setSystemTime(new Date('2026-07-16T10:01:00Z'))
    invoke.mockResolvedValueOnce({
      data: null,
      error: new FunctionsHttpError(new Response('Unauthorized', { status: 401 })),
    })

    await flushBetaFeedbackQueue('user-a')

    expect(await listQueuedFeedback('user-a')).toEqual([
      expect.objectContaining({ state: 'pending', attempts: 1 }),
    ])
  })

  it('links detailed thumbs-down feedback to the originating chat response', async () => {
    invoke.mockResolvedValueOnce({
      data: {
        id: 'server-id',
        shortId: 'SERVER',
        state: 'received',
        createdAt: '2026-07-16T10:01:00Z',
      },
      error: null,
    })
    const { submitBetaFeedback } = await import('./betaFeedback')

    await submitBetaFeedback({
      category: 'ai_response',
      source: 'thumbs_down',
      reasons: ['incorrect', 'missing_context'],
      message: 'The cited balance is wrong.',
      allowContact: false,
      includeDiagnostics: false,
      ownerId: 'user-a',
      context: {
        sessionId: 'session-123',
        interactionId: 'interaction-456',
        messageId: 'message-789',
      },
    })

    expect(invoke).toHaveBeenCalledWith(
      'submit-beta-feedback',
      expect.objectContaining({
        body: expect.objectContaining({
          reasons: ['incorrect', 'missing_context'],
          reason: 'incorrect',
          context: {
            session_id: 'session-123',
            interaction_id: 'interaction-456',
            message_id: 'message-789',
          },
        }),
      })
    )
  })

  it('never retains more than twenty offline submissions', async () => {
    let sequence = 0
    randomUUID.mockImplementation(() => {
      sequence += 1
      return `00000000-0000-4000-8000-${String(sequence).padStart(12, '0')}`
    })
    invoke.mockRejectedValue(new TypeError('offline'))
    const { listQueuedFeedback, submitBetaFeedback } = await import('./betaFeedback')
    const submission = {
      category: 'bug' as const,
      source: 'settings' as const,
      message: 'The import stopped before completion.',
      allowContact: false,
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
    invoke.mockRejectedValueOnce(new TypeError('offline'))
    const { flushBetaFeedbackQueue, listQueuedFeedback, submitBetaFeedback } = await import(
      './betaFeedback'
    )
    await submitBetaFeedback({
      category: 'bug',
      source: 'settings',
      message: 'Private feedback from user A.',
      allowContact: false,
      includeDiagnostics: false,
      ownerId: 'user-a',
    })
    vi.setSystemTime(new Date('2026-07-16T10:01:00Z'))
    invoke.mockClear()

    await flushBetaFeedbackQueue('user-b')

    expect(invoke).not.toHaveBeenCalled()
    expect(await listQueuedFeedback('user-a')).toHaveLength(1)
  })

  it('deletes expired feedback without requiring an authenticated owner', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-07-16T10:00:00Z'))
    invoke.mockRejectedValueOnce(new TypeError('offline'))
    const { pruneExpiredBetaFeedbackQueue, submitBetaFeedback } = await import('./betaFeedback')
    await submitBetaFeedback({
      category: 'bug',
      source: 'settings',
      message: 'This local body must expire.',
      allowContact: false,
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
