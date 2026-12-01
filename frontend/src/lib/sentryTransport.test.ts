import { BrowserClient, Scope, createTransport, defaultStackParser } from '@sentry/react'
import {
  parseEnvelope,
  type Envelope,
  type TransportMakeRequestResponse,
} from '@sentry/core/browser'
import { IDBFactory } from 'fake-indexeddb'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { SentryEventPolicy } from '../../../packages/telemetry/sentry-event-policy'
import { makeRendererTransport, submitFeedbackEnvelope } from './sentryTransport'

beforeEach(() => vi.stubGlobal('indexedDB', new IDBFactory()))
afterEach(() => vi.unstubAllGlobals())

const optIn = () => ({ crashReports: true, productAnalytics: true })
function fixture(choices = optIn()) {
  let saved: string | null = null
  const storage = {
    read: () => saved,
    write: (value: string) => {
      saved = value
    },
  }
  const requests: Envelope[] = []
  let response = async (_env: Envelope): Promise<TransportMakeRequestResponse> => ({
    statusCode: 200,
  })
  function start() {
    const policy = new SentryEventPolicy(storage)
    const renderer = makeRendererTransport(
      policy,
      async (action) => await action(),
      () => choices,
      (options) =>
        createTransport({ ...options, bufferSize: 1 }, async ({ body }) => {
          const env = parseEnvelope(body)
          requests.push(env)
          return response(env)
        })
    )
    const client = new BrowserClient({
      dsn: 'https://public@example.com/1',
      stackParser: defaultStackParser,
      integrations: [],
      sendClientReports: false,
      transport: renderer.transport,
      beforeSend: (event, hint) =>
        policy.beforeSend(event as unknown as Record<string, unknown>, hint) as typeof event | null,
    })
    client.init()
    const scope = new Scope()
    scope.setClient(client)
    const capture = (eventId: string, message: string) =>
      scope.captureEvent(
        { event_id: eventId, message },
        {
          attachments: [
            {
              filename: 'evidence.txt',
              data: Uint8Array.from(new TextEncoder().encode('original sample evidence')),
            },
          ],
        }
      )
    return { client, capture, prune: renderer.prune }
  }
  return {
    start,
    choices,
    requests,
    respond: (next: typeof response) => {
      response = next
    },
    claims: () => Object.values(JSON.parse(saved || '{}').claims ?? {}),
  }
}
function envelope(type: string, id: string): Envelope {
  if (type === 'trace_metric') return [{ event_id: id }, [[{ type }, { items: [{
    type: 'counter', name: 'vestry.product.event', value: 1, timestamp: 1, trace_id: '0'.repeat(32),
    attributes: { 'vestry.metric_dimensions': { type: 'array', value: ['event_name'] },
      event_name: { type: 'string', value: 'app_started' } },
  }] }]]] as unknown as Envelope
  return [
    { event_id: id, sent_at: new Date().toISOString() },
    [[{ type }, { event_id: id }]],
  ] as Envelope
}

it.each([
  [true, true],
  [true, false],
  [false, true],
  [false, false],
])(
  'checks error/log and metric consent independently and only bypasses the queue for a submitted feedback (crash=%s, analytics=%s)',
  async (crashReports, productAnalytics) => {
    const run = fixture({ crashReports, productAnalytics })
    const { client } = run.start()
    for (const type of ['event', 'log', 'trace_metric', 'feedback'])
      await client.sendEnvelope(envelope(type, type))
    await client.sendEnvelope(submitFeedbackEnvelope(envelope('feedback', 'manual')))
    expect(run.requests.map(([header]) => header.event_id)).toEqual([
      ...(crashReports ? ['event'] : []),
      ...(productAnalytics ? ['trace_metric'] : []),
      'manual',
    ])
    await client.close(100)
  }
)

it('replays the first complete envelope after restart and a 503, and retains its confirmed claim', async () => {
  const run = fixture()
  run.respond(async () => {
    throw new Error('offline')
  })
  const first = run.start()
  first.capture('first', 'root cause')
  await vi.waitFor(() =>
    expect(run.claims()).toEqual([expect.not.objectContaining({ pendingUntil: expect.anything() })])
  )
  await first.client.close(100)
  run.respond(async () => ({ statusCode: 503 }))
  const restarted = run.start()
  restarted.capture('duplicate', 'root cause')
  await restarted.client.getTransport()!.flush()
  await vi.waitFor(() => expect(run.requests).toHaveLength(2))
  run.respond(async () => ({ statusCode: 200 }))
  await restarted.client.getTransport()!.flush()
  await vi.waitFor(() => expect(run.requests).toHaveLength(3))
  expect(run.requests.map(([header]) => header.event_id)).toEqual(['first', 'first', 'first'])
  expect(run.requests[2][1].map(([header]) => header.type)).toEqual(['event'])
  expect(JSON.stringify(run.requests)).not.toContain('original sample evidence')
  restarted.capture('after-replay', 'root cause')
  await restarted.client.close(100)
  expect(run.requests).toHaveLength(3)
})

it('releases a rejected replay and discards revoked data and feedback before the next opt-in', async () => {
  const run = fixture()
  run.respond(async () => {
    throw new Error('offline')
  })
  const { client, capture, prune } = run.start()
  capture('rejected', 'First issue')
  await vi.waitFor(() =>
    expect(run.claims()).toEqual([expect.not.objectContaining({ pendingUntil: expect.anything() })])
  )
  run.respond(async () => ({ statusCode: 413 }))
  await client.getTransport()!.flush()
  await vi.waitFor(() => expect(run.claims()).toHaveLength(0))
  run.respond(async () => {
    throw new Error('offline')
  })
  capture('second', 'First issue')
  await vi.waitFor(() =>
    expect(run.claims()).toEqual([expect.not.objectContaining({ pendingUntil: expect.anything() })])
  )
  await client.sendEnvelope(submitFeedbackEnvelope(envelope('feedback', 'user-feedback')))
  run.choices.crashReports = false
  await prune(run.choices)
  expect(run.claims()).toHaveLength(0)
  const beforeOptIn = run.requests.length
  run.choices.crashReports = true
  run.respond(async () => ({ statusCode: 200 }))
  capture('new-consent', 'First issue')
  await client.getTransport()!.flush()
  await vi.waitFor(() => expect(run.requests.at(-1)?.[0].event_id).toBe('new-consent'))
  await new Promise((resolve) => setTimeout(resolve, 150))
  expect(run.requests.slice(beforeOptIn).map(([header]) => header.event_id)).toEqual([
    'new-consent',
  ])
  expect(run.requests.filter(([header]) => header.event_id === 'user-feedback')).toHaveLength(1)
  await client.close(100)
})

it('releases the thirty-first distinct claim when the offline queue is full', async () => {
  const run = fixture()
  run.respond(async () => {
    throw new Error('offline')
  })
  const { client, capture } = run.start()
  for (let i = 0; i < 30; i++) await client.sendEnvelope(envelope('event', `seed-${i}`))
  capture('overflow', 'Overflowed report')
  await vi.waitFor(() => {
    expect(run.requests).toHaveLength(31)
    expect(run.claims()).toHaveLength(0)
  })
  run.respond(async () => ({ statusCode: 200 }))
  capture('retry', 'Overflowed report')
  await vi.waitFor(() => expect(run.requests[31][0].event_id).toBe('retry'))
  await client.close(100)
})

it('retains an SDK transport-buffer overflow and replays it after the busy request', async () => {
  const run = fixture()
  let resume!: (response: { statusCode: number }) => void
  run.respond(
    () =>
      new Promise((resolve) => {
        resume = resolve
      })
  )
  const { client, capture } = run.start()
  capture('busy', 'Blocking request')
  await vi.waitFor(() => expect(run.requests).toHaveLength(1))
  capture('buffer-full', 'Independent fault')
  await vi.waitFor(() =>
    expect(run.claims()).toContainEqual(
      expect.objectContaining({ eventId: 'buffer-full', family: 'exception' })
    )
  )
  await vi.waitFor(() =>
    expect(run.claims()).toContainEqual(
      expect.not.objectContaining({ pendingUntil: expect.anything() })
    )
  )
  resume({ statusCode: 200 })
  run.respond(async () => ({ statusCode: 200 }))
  await client.getTransport()!.flush()
  await vi.waitFor(() =>
    expect(run.requests.map(([header]) => header.event_id)).toEqual(['busy', 'buffer-full'])
  )
  await client.close(100)
})

it.each([200, 429])('drops rate-limited errors without replay after a %s response', async statusCode => {
  const run = fixture()
  const { client, capture } = run.start()
  run.respond(async () => ({
    statusCode, headers: { 'x-sentry-rate-limits': '60:error:organization', 'retry-after': null },
  }))
  await client.sendEnvelope(envelope('client_report', 'seed-limit'))
  run.respond(async () => ({ statusCode: 200 }))
  capture('limited', 'Actual server failure')
  await client.flush(100)
  expect(run.claims()).toEqual([])
  expect(run.requests).toHaveLength(1)
  const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 61_000)
  try {
    await client.getTransport()!.flush()
    await new Promise(resolve => setTimeout(resolve, 150))
    expect(run.requests).toHaveLength(1)
    capture('new-occurrence', 'Actual server failure')
    await client.flush(100)
    expect(run.requests.map(([header]) => header.event_id)).toEqual(['seed-limit', 'new-occurrence'])
  } finally {
    clock.mockRestore()
    await client.close(100)
  }
})

it('replays the original queued record after a renderer stops during its replay', async () => {
  const run = fixture()
  run.respond(async () => {
    throw new Error('offline')
  })
  const first = run.start()
  first.capture('original', 'Replay interrupted')
  await vi.waitFor(() =>
    expect(run.claims()).toEqual([expect.not.objectContaining({ pendingUntil: expect.anything() })])
  )
  await first.client.close(100)
  let release!: (value: { statusCode: number }) => void
  run.respond(
    () =>
      new Promise((resolve) => {
        release = resolve
      })
  )
  const stalled = run.start()
  await stalled.client.getTransport()!.flush()
  await vi.waitFor(() => expect(run.requests).toHaveLength(2))
  const next = run.start()
  run.respond(async () => ({ statusCode: 200 }))
  const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 61_000)
  try {
    await next.client.getTransport()!.flush()
    await vi.waitFor(() =>
      expect(run.requests.map(([header]) => header.event_id)).toEqual([
        'original',
        'original',
        'original',
      ])
    )
    expect(run.requests[2][1].map(([item]) => item.type)).toEqual(['event'])
  } finally {
    clock.mockRestore()
    release({ statusCode: 200 })
    await stalled.client.close(100)
    await next.client.close(100)
  }
})

it('does not store an in-flight failure after revoke and re-enable', async () => {
  const run = fixture()
  let fail!: (error: Error) => void
  run.respond(
    () =>
      new Promise((_resolve, reject) => {
        fail = reject
      })
  )
  const { client, capture, prune } = run.start()
  capture('old-choice', 'Delayed request')
  await vi.waitFor(() => expect(run.requests).toHaveLength(1))
  run.choices.crashReports = false
  await prune(run.choices)
  run.choices.crashReports = true
  fail(new Error('offline'))
  run.respond(async () => ({ statusCode: 200 }))
  capture('new-choice', 'Delayed request')
  await client.getTransport()!.flush()
  await vi.waitFor(() => expect(run.requests).toHaveLength(2))
  await new Promise((resolve) => setTimeout(resolve, 200))
  expect(run.requests.map(([header]) => header.event_id)).toEqual(['old-choice', 'new-choice'])
  await client.close(100)
})

it('restores eligibility after browser queue eviction while keeping the delivered claim', async () => {
  const run = fixture()
  const first = run.start()
  first.capture('ack', 'Delivered fault')
  await vi.waitFor(() =>
    expect(run.claims()).toContainEqual(
      expect.not.objectContaining({ pendingUntil: expect.anything() })
    )
  )
  run.respond(async () => {
    throw new Error('offline')
  })
  first.capture('lost', 'Evicted fault')
  await vi.waitFor(() =>
    expect(run.claims()).toContainEqual(expect.objectContaining({ eventId: 'lost', queued: true }))
  )
  await first.client.close(100)
  const deletion = indexedDB.deleteDatabase('sentry-offline')
  await new Promise((resolve, reject) => {
    deletion.onsuccess = resolve
    deletion.onerror = reject
  })
  const next = run.start()
  await next.prune(run.choices)
  const attemptsBeforeRecovery = run.requests.length
  run.respond(async () => ({ statusCode: 200 }))
  next.capture('duplicate', 'Delivered fault')
  next.capture('retried', 'Evicted fault')
  await vi.waitFor(() =>
    expect(run.requests.slice(attemptsBeforeRecovery).map(([header]) => header.event_id)).toEqual(['retried'])
  )
  await next.client.close(100)
})

it('wakes a failed replay read with backoff and lets an empty store go idle', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const run = fixture()
  const { client } = run.start()
  try {
    run.respond(async () => { throw new Error('offline') })
    await client.sendEnvelope(envelope('event', 'stored'))
    run.respond(async () => ({ statusCode: 200 }))
    const open = vi.spyOn(indexedDB, 'open')
    open.mockImplementationOnce(() => { throw new DOMException('Busy', 'UnknownError') })
    await client.getTransport()!.flush()
    await vi.advanceTimersByTimeAsync(100)
    expect(open).toHaveBeenCalledTimes(1)
    expect(run.requests).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(4_999)
    expect(open).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(101)
    await vi.waitFor(() => expect(run.requests.map(([header]) => header.event_id)).toEqual(['stored', 'stored']))
    await vi.waitFor(() => expect(open).toHaveBeenCalledTimes(4))
    await vi.advanceTimersByTimeAsync(60_000)
    expect(open).toHaveBeenCalledTimes(4)
  } finally {
    vi.useRealTimers()
    await client.close(100)
  }
})
