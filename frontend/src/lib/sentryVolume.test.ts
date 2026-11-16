// Acceptance over real SDK envelopes: duplicates cannot consume event quota.
import { BrowserClient, Scope, defaultStackParser, dedupeIntegration, makeBrowserOfflineTransport } from '@sentry/react'
import { indexedDB } from 'fake-indexeddb'
import { afterEach, expect, it, vi } from 'vitest'
import { SentryEventPolicy, sentryFailureIdentity } from '../../../packages/telemetry/sentry-event-policy'
import { ChatWsClient } from '@/shared/api/ws'

const bridge = vi.hoisted(() => ({ capture: (..._args: unknown[]): unknown => undefined, recover: (_family: string, _sessionId?: string) => {} }))
vi.mock('@/lib/telemetry', () => ({
  captureTelemetryError: (...args: unknown[]) => bridge.capture(...args),
  recoverTelemetryFailure: (family: string, sessionId?: string) => bridge.recover(family, sessionId),
}))
vi.mock('@/lib/supabaseClient', () => ({ getSupabaseAccessToken: async () => 'synthetic-token' }))
vi.mock('@/shared/api/runtime', () => ({ getApiBaseUrl: () => 'http://localhost:8000', isLocalAppMode: () => false }))

class Socket {
  static OPEN = 1
  static CONNECTING = 0
  static instances: Socket[] = []
  readyState = 0
  onopen?: () => void
  onmessage?: (event: { data: string }) => void
  onclose?: (event: { code: number; wasClean: boolean }) => void
  sent: { id: string }[] = []
  constructor() { Socket.instances.push(this) }
  send(data: string) { this.sent.push(JSON.parse(data)) }
  close() { this.readyState = 3 }
  open() { this.readyState = 1; this.onopen?.() }
  emit(data: unknown) { this.onmessage?.({ data: JSON.stringify(data) }) }
}

function sdk(dedupe = false, policy = new SentryEventPolicy()) {
  let count = 0
  let attachments = 0
  let first: unknown
  const client = new BrowserClient({
    dsn: 'https://public@example.com/1', stackParser: defaultStackParser,
    integrations: dedupe ? [dedupeIntegration()] : [], sendClientReports: false,
    beforeSend: (event, hint) => policy.beforeSend(event as unknown as Record<string, unknown>, hint) as unknown as typeof event,
    transport: () => ({ send: async (envelope) => {
      for (const [header] of envelope[1]) {
        if (header.type === 'event') count++
        if (header.type === 'attachment') attachments++
      }
      first ??= envelope
      return { statusCode: 200 }
    }, flush: async () => true }),
  })
  client.init()
  client.on('afterSendEvent', policy.afterSend)
  const scope = new Scope()
  scope.setClient(client)
  scope.setUser({ id: 'audit-user', username: 'synthetic-user' })
  bridge.recover = (family, sessionId) => policy.recovered(family, sessionId)
  bridge.capture = (error, code, context) => scope.captureException(error, {
    captureContext: { tags: { error_code: String(code) }, contexts: { operation: context as Record<string, unknown> } },
  })
  return { client, scope, policy, count: () => count, attachments: () => attachments, first: () => first }
}

async function connected() {
  Socket.instances = []
  vi.stubGlobal('WebSocket', Socket)
  const ws = new ChatWsClient()
  await ws.connect('audit-session')
  Socket.instances.at(-1)!.open()
  return ws
}

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

it('measures 10000 identical corrupt frames through real WS and real SDK', async () => {
  const sent = sdk()
  const ws = await connected()
  const frame = { method: 'vestry/tool/result', seq: 17, params: { run_id: 'audit-run' } }
  for (let n = 0; n < 10000; n++) {
    Socket.instances[0].emit(frame)
    if (n % 200 === 0) await sent.client.flush()
  }
  await sent.client.flush()
  expect(sent.count()).toBe(1)
  expect(sent.attachments()).toBe(1)
  expect(sent.policy.suppressedCount).toBe(9999)
  const items = (sent.first() as [unknown, [{ type: string; filename?: string }, unknown][]])[1]
  const event = items.find(([header]) => header.type === 'event')![1] as { user: { id: string }; tags: Record<string, unknown> }
  expect(event.user.id).toBe('audit-user')
  expect(event.tags.request_id).toBe(Socket.instances[0].sent[0].id)
  const attachment = items.find(([header]) => header.filename === 'vestry-reproduction.json')![1] as Uint8Array
  expect(JSON.parse(new TextDecoder().decode(attachment)).inputs.frame).toEqual(frame)
  console.log(JSON.stringify({ scenario: 'same_corrupt_frame', attempts: 10000, events: sent.count(), attachments: sent.attachments(), desired_events: 1 }))
  ws.close()
  await sent.client.close()
}, 30000)

it.each([[false, false, 1], [false, true, 2]] as const)(
  'SDK ablation dedupe=%s alternating=%s', async (dedupe, alternating, expected) => {
    const sent = sdk(dedupe)
    for (let n = 0; n < 10000; n++) {
      const message = alternating && n % 2 ? 'Failure B' : 'Failure A'
      const error = new Error(message)
      error.stack = `Error: ${message}\n    at reproduce (http://localhost/app.js:10:2)`
      sent.scope.captureException(error)
      if (n % 200 === 0) await sent.client.flush()
    }
    await sent.client.flush()
    expect(sent.count()).toBe(expected)
    console.log(JSON.stringify({ scenario: 'sdk_ablation', dedupe, alternating, attempts: 10000, events: sent.count() }))
    await sent.client.close()
  }, 30000)

it('measures 1000 native disconnects before subscription can recover', async () => {
  vi.useFakeTimers()
  const sent = sdk()
  const ws = await connected()
  for (let n = 0; n < 1000; n++) {
    const socket = Socket.instances.at(-1)!
    socket.onclose?.({ code: 1006, wasClean: false })
    await vi.advanceTimersByTimeAsync(Math.min(15000, 500 * 2 ** n))
    Socket.instances.at(-1)!.open()
  }
  ws.close()
  vi.useRealTimers()
  await sent.client.flush()
  expect(sent.count()).toBe(1)
  expect(Socket.instances.length).toBe(1001)
  console.log(JSON.stringify({ scenario: 'unrecovered_disconnect', attempts: 1000, events: sent.count(), desired_events: 1 }))
  ws.close()
  await sent.client.close()
}, 30000)

it('permanent bootstrap failure stops retry and produces no secondary frontend event', async () => {
  vi.useFakeTimers()
  const sent = sdk()
  const ws = await connected()
  const socket = Socket.instances[0]
  socket.emit({ id: socket.sent[0].id, error: { code: -32603, message: 'bootstrap failed', data: { code: 'CHAT_BOOTSTRAP_FAILED', retryable: false } } })
  await Promise.resolve()
  await Promise.resolve()
  socket.onclose?.({ code: 1011, wasClean: false })
  await vi.advanceTimersByTimeAsync(24 * 60 * 60 * 1000)
  ws.close()
  vi.useRealTimers()
  await sent.client.flush()
  expect(sent.count()).toBe(0)
  expect(Socket.instances.length).toBe(1)
  console.log(JSON.stringify({ scenario: 'permanent_bootstrap', simulated_hours: 24, frontend_events: sent.count(), sockets: Socket.instances.length }))
  ws.close()
  await sent.client.close()
})

it('allows one new event after a successful subscription ends the outage', async () => {
  vi.useFakeTimers()
  const sent = sdk()
  const ws = await connected()
  Socket.instances[0].onclose?.({ code: 1006, wasClean: false })
  await vi.advanceTimersByTimeAsync(500)
  const recovered = Socket.instances.at(-1)!
  recovered.open()
  recovered.emit({ id: recovered.sent[0].id, result: {} })
  await Promise.resolve()
  await Promise.resolve()
  recovered.onclose?.({ code: 1006, wasClean: false })
  ws.close()
  vi.useRealTimers()
  await sent.client.flush()
  expect(sent.count()).toBe(2)
  await sent.client.close()
})

it('persists claims across SDK reconstruction and interleaved windows; new release remains visible', async () => {
  let saved: string | null = null
  const storage = { read: () => saved, write: (value: string) => { saved = value } }
  const first = new SentryEventPolicy(storage)
  const second = new SentryEventPolicy(storage)
  const event = (id: string, release = 'release-1') => ({ event_id: id, release, message: 'same failure' })
  expect(first.beforeSend(event('first'))).not.toBeNull()
  expect(second.beforeSend(event('second'))).toBeNull()
  expect(first.beforeSend({ ...event('third'), message: 'different failure' })).not.toBeNull()
  expect(second.beforeSend(event('fourth'))).toBeNull()
  expect(new SentryEventPolicy(storage).beforeSend(event('restart'))).toBeNull()
  expect(second.beforeSend(event('new-release', 'release-2'))).not.toBeNull()
  expect(saved).not.toContain('same failure')
})

it('reports independent session outages through the SDK and recovers only the matching session', async () => {
  const sent = sdk()
  const capture = (sessionId: string) => {
    const error = new Error('Chat WebSocket disconnected')
    error.stack = 'Error: Chat WebSocket disconnected\n    at onclose (http://localhost/app.js:10:2)'
    sent.scope.captureException(error, {
      captureContext: { tags: { error_code: 'chat_ws_disconnected' }, contexts: { operation: { session_id: sessionId } } },
    })
  }
  try {
    capture('session-a')
    capture('session-b')
    await sent.client.flush()
    expect(sent.count()).toBe(2)
    capture('session-a')
    capture('session-b')
    await sent.client.flush()
    expect(sent.count()).toBe(2)
    sent.policy.recovered('chat_ws_disconnected', 'session-a')
    capture('session-a')
    capture('session-b')
    await sent.client.flush()
    expect(sent.count()).toBe(3)
  } finally {
    await sent.client.close()
  }
})

it('persists independent session outage claims across windows', () => {
  let saved: string | null = null
  const storage = { read: () => saved, write: (value: string) => { saved = value } }
  const first = new SentryEventPolicy(storage)
  const second = new SentryEventPolicy(storage)
  const event = (session: string) => ({ message: 'Disconnected', tags: { error_code: 'chat_ws_disconnected', session_id: session } })
  expect(first.beforeSend(event('session-a'))).not.toBeNull()
  expect(second.beforeSend(event('session-b'))).not.toBeNull()
  expect(first.beforeSend(event('session-b'))).toBeNull()
  second.recovered('chat_ws_disconnected', 'session-a')
  expect(first.beforeSend(event('session-b'))).toBeNull()
  expect(new SentryEventPolicy(storage).beforeSend(event('session-a'))).not.toBeNull()
})

it('does not make volatile IDs into new errors, but preserves distinct stack and validation failures', () => {
  const event = { release: 'v1', exception: { values: [{ type: 'ValidationError', value: 'bad data',
    stacktrace: { frames: [{ filename: 'http://localhost/app.js', function: 'decode', lineno: 5 }] } }] } }
  const hint = (request: string, path: string, schema = 4) => ({ originalException: {
    issues: [{ code: 'invalid_type', path: [path, 17], expected: 'string' }],
    vestryFailure: { operation: 'attribution.read', identity: { session_id: request, schema_version: schema } },
  }, captureContext: { tags: { request_id: request } } })
  const first = sentryFailureIdentity(event, hint('request-1', 'name')).key
  expect(sentryFailureIdentity(event, hint('request-2', 'name')).key).toBe(first)
  expect(sentryFailureIdentity(event, hint('request-2', 'id')).key).not.toBe(first)
  expect(sentryFailureIdentity(event, hint('request-2', 'name', 5)).key).not.toBe(first)
  const changed = structuredClone(event)
  changed.exception.values[0].stacktrace.frames[0].lineno = 6
  expect(sentryFailureIdentity(changed, hint('request-1', 'name')).key).not.toBe(first)
})

it('does not permanently suppress a sample rejected by the transport', () => {
  let saved: string | null = null
  const storage = { read: () => saved, write: (value: string) => { saved = value } }
  const policy = new SentryEventPolicy(storage)
  const first = { event_id: 'failed-delivery', message: 'Cannot load history' }
  expect(policy.beforeSend({ ...first })).not.toBeNull()
  expect(policy.beforeSend({ ...first, event_id: 'duplicate' })).toBeNull()
  policy.afterSend(first, { statusCode: 503 })
  expect(new SentryEventPolicy(storage).beforeSend({ ...first, event_id: 'retry' })).not.toBeNull()
  policy.afterSend({ event_id: 'retry' }, { statusCode: 200 })
  expect(policy.beforeSend({ ...first, event_id: 'after-success' })).toBeNull()
})

it('keeps runtime deduplication when persistent storage is unavailable', () => {
  const policy = new SentryEventPolicy({ read: () => { throw new Error('Unavailable') }, write: () => { throw new Error('Full') } })
  expect(policy.beforeSend({ message: 'failure' })).not.toBeNull()
  expect(policy.beforeSend({ message: 'failure' })).toBeNull()
  expect(policy.suppressedCount).toBe(1)
})

it('retains the first complete envelope offline and delivers it after transport reconstruction', async () => {
  vi.stubGlobal('indexedDB', indexedDB)
  const dbName = `sentry-policy-${crypto.randomUUID()}`
  const bytes = Uint8Array.from(new TextEncoder().encode('{"original_input":"END_CANARY"}'))
  const envelope = [{ event_id: 'original-event' }, [
    [{ type: 'event' }, { event_id: 'original-event', message: 'original failure' }],
    [{ type: 'attachment', length: bytes.length, filename: 'vestry-reproduction.json' }, bytes],
  ]] as Parameters<ReturnType<ReturnType<typeof makeBrowserOfflineTransport>>['send']>[0]
  const offline = makeBrowserOfflineTransport(() => ({ send: async () => { throw new Error('offline') }, flush: async () => true }))({
    url: 'https://example.com', recordDroppedEvent: () => {}, dbName,
  })
  await offline.send(envelope)
  const accepted: unknown[] = []
  const online = makeBrowserOfflineTransport(() => ({ send: async value => { accepted.push(value); return { statusCode: 200 } }, flush: async () => true }))({
    url: 'https://example.com', recordDroppedEvent: () => {}, dbName,
  })
  await online.flush()
  await vi.waitFor(() => expect(accepted).toHaveLength(1))
  const restored = accepted[0] as typeof envelope
  expect(restored[0].event_id).toBe('original-event')
  const payload = restored[1][1][1]
  const content = typeof payload === 'string' ? JSON.parse(payload) :
    ArrayBuffer.isView(payload) ? JSON.parse(new TextDecoder().decode(payload as Uint8Array)) : payload
  expect(content).toEqual({ original_input: 'END_CANARY' })
})
