// Acceptance over real SDK envelopes: duplicates cannot consume event quota.
import { BrowserClient, Scope, defaultStackParser, dedupeIntegration, makeBrowserOfflineTransport } from '@sentry/react'
import { indexedDB } from 'fake-indexeddb'
import { afterEach, expect, it, vi } from 'vitest'
import { SentryEventPolicy, sentryFailureIdentity } from '../../../packages/telemetry/sentry-event-policy'
import { diagnosticApiRoute } from '../../../packages/telemetry/sentry'
import { ChatWsClient } from '@/shared/api/ws'
import { makeRendererTransport } from './sentryTransport'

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
  expect(sent.attachments()).toBe(0)
  const items = (sent.first() as [unknown, [{ type: string; filename?: string }, unknown][]])[1]
  const event = items.find(([header]) => header.type === 'event')![1] as { user: { id: string }; tags: Record<string, unknown> }
  expect(event.user.id).toBe('audit-user')
  expect(event.tags.request_id).toBe(Socket.instances[0].sent[0].id)
  expect(event.tags.failure_operation).toBe('chat.frame.decode')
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

it('reports only the exhausted connection after a day-long outage', async () => {
  vi.useFakeTimers()
  const sent = sdk()
  const ws = await connected()
  for (let n = 0; n < 9; n++) {
    const socket = Socket.instances.at(-1)!
    socket.onclose?.({ code: 1006, wasClean: false })
    await vi.advanceTimersByTimeAsync(Math.min(15000, 500 * 2 ** n))
    const replacement = Socket.instances.at(-1)!
    if (replacement !== socket) replacement.open()
  }
  await vi.advanceTimersByTimeAsync(24 * 60 * 60 * 1000)
  vi.useRealTimers()
  await sent.client.flush()
  expect(sent.count()).toBe(1)
  expect(Socket.instances).toHaveLength(9)
  const [, items] = sent.first() as [unknown, [{ type: string }, { tags: Record<string, string> }][]]
  expect(items.find(([header]) => header.type === 'event')?.[1].tags.error_code).toBe('chat_ws_connect_failed')
  console.log(JSON.stringify({ scenario: 'unrecovered_disconnect', attempts: Socket.instances.length, events: sent.count(), desired_events: 1 }))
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

it('does not charge transient disconnects before or after successful recovery', async () => {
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
  expect(sent.count()).toBe(0)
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
    const error = new Error('Unable to reconnect')
    error.stack = 'Error: Unable to reconnect\n    at onclose (http://localhost/app.js:10:2)'
    sent.scope.captureException(error, {
      captureContext: { tags: { error_code: 'chat_ws_connect_failed' }, contexts: { operation: { session_id: sessionId } } },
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
    sent.policy.recovered('chat_ws_connect_failed', 'session-a')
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
  const event = (session: string) => ({ message: 'Disconnected', tags: { error_code: 'chat_ws_connect_failed', session_id: session } })
  expect(first.beforeSend(event('session-a'))).not.toBeNull()
  expect(second.beforeSend(event('session-b'))).not.toBeNull()
  expect(first.beforeSend(event('session-b'))).toBeNull()
  second.recovered('chat_ws_connect_failed', 'session-a')
  expect(first.beforeSend(event('session-b'))).toBeNull()
  expect(new SentryEventPolicy(storage).beforeSend(event('session-a'))).not.toBeNull()
})

it('keeps new server failure types and socket close codes visible during one outage', () => {
  const policy = new SentryEventPolicy()
  function capture(failureType: string, closeCode: number) {
    return policy.beforeSend({
      tags: { error_code: 'chat_ws_connect_failed' },
      message: 'Chat connection failed',
      contexts: { operation: { session_id: 'same-session', stage: 'connect', failure_type: failureType, close_code: closeCode } },
    })
  }
  expect(capture('TimeoutError', 1006)).not.toBeNull()
  expect(capture('TimeoutError', 1006)).toBeNull()
  expect(capture('ConnectionError', 1006)).not.toBeNull()
  expect(capture('TimeoutError', 1011)).not.toBeNull()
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

it('retains the original SDK sample across changing references and opaque request IDs', async () => {
  const sent = sdk()
  function capture(index: number, reason: string, code: string) {
    const request = `external-key-${index}`
    const message = `${reason} tr_${index} in request ${request}`
    const error = Object.assign(new Error(message), { code })
    error.stack = `Error: ${message}\n    at readReference (app:///main.js:8:12)`
    sent.scope.captureException(error, { captureContext: { tags: { request_id: request } } })
  }
  try {
    for (let index = 0; index < 100; index++) capture(index, 'Unknown tool result', 'LOOKUP_FAILED')
    await sent.client.flush()
    expect(sent.count()).toBe(1)
    expect(JSON.stringify(sent.first())).not.toContain('Unknown tool result tr_0 in request external-key-0')
    capture(100, 'Expired tool result', 'LOOKUP_FAILED')
    capture(101, 'Unknown tool result', 'READ_DENIED')
    await sent.client.flush()
    expect(sent.count()).toBe(2)
  } finally { await sent.client.close() }
})

it('normalizes dynamic message-only and validation errors without merging status or field changes', () => {
  const policy = new SentryEventPolicy()
  const message = (id: string, status: number) => ({
    logentry: { message: `Request ${id} failed with HTTP ${status}` },
  })
  expect(policy.beforeSend(message('315b2819-5818-425f-aae1-e618ca4fd1a4', 403))).not.toBeNull()
  expect(policy.beforeSend(message('d1ee0368-9b23-4761-b000-5a28ce366ce9', 403))).toBeNull()
  expect(policy.beforeSend(message('d1ee0368-9b23-4761-b000-5a28ce366ce9', 404))).not.toBeNull()
  const hint = (ref: string, field: string) => ({
    originalException: { issues: [{ code: 'custom', path: [field, ref], message: `Unknown reference ${ref}` }] },
  })
  expect(policy.beforeSend({ message: 'Validation failed' }, hint('tr_1', 'source'))).not.toBeNull()
  expect(policy.beforeSend({ message: 'Validation failed' }, hint('tr_2', 'source'))).toBeNull()
  expect(policy.beforeSend({ message: 'Validation failed' }, hint('tr_2', 'destination'))).not.toBeNull()
})

it('keeps distinct native error codes and HTTP causes while coalescing changing filenames', () => {
  const policy = new SentryEventPolicy()
  function missingFile(path: string, code: string) {
    const error = Object.assign(new Error(`${code}: unlink '${path}'`), { code, syscall: 'unlink' })
    return policy.beforeSend({ exception: { values: [{ type: 'Error', value: error.message }] } }, {
      originalException: error,
    })
  }
  expect(missingFile('/tmp/alpha', 'ENOENT')).not.toBeNull()
  expect(missingFile('/tmp/beta', 'ENOENT')).toBeNull()
  expect(missingFile('/tmp/alpha', 'EACCES')).not.toBeNull()
  function httpFailure(code: string) {
    return policy.beforeSend({ message: 'Rejected' }, {
      originalException: { status: 409, body: { detail: { code } } },
    })
  }
  expect(httpFailure('revision_conflict')).not.toBeNull()
  expect(httpFailure('duplicate_submission')).not.toBeNull()
})

it('sends real exceptions with incidental issues properties and preserves distinct messages', async () => {
  const sent = sdk()
  function capture(message: string, issues: unknown) {
    const error = Object.assign(new Error(message), { issues })
    error.stack = `Error: ${message}\n    at persist (app:///main.js:8:12)`
    sent.scope.captureException(error)
  }
  try {
    capture('Read failed', [null])
    capture('Read failed', [{ code: 'invalid_type', path: ['name'] }, null])
    capture('Write failed', [])
    capture('Permission denied', [{ path: ['name'] }])
    await sent.client.flush()
    expect(sent.count()).toBe(3)
    expect(JSON.stringify(sent.first())).not.toContain('Read failed')
  } finally { await sent.client.close() }
})

it('reports each failing API resource once across entity IDs and queries', async () => {
  const sent = sdk()
  function capture(endpoint: string) {
    const error = Object.assign(new Error(`upstream rejected row ${endpoint}`), { status: 503 })
    error.stack = 'Error: Service unavailable\n    at request (app:///main.js:4:2)'
    sent.scope.captureException(error, { captureContext: {
      tags: { error_code: 'api_request_failed' },
      contexts: { operation: { method: 'GET', api_route: diagnosticApiRoute(endpoint), stage: 'response_body' } },
    } })
  }
  try {
    capture('/accounts/54?period=1')
    capture('/accounts/802?period=2')
    capture('https://api.test/accounts/315b2819-5818-425f-aae1-e618ca4fd1a4/#details')
    await sent.client.flush()
    expect(sent.count()).toBe(1)
    expect(JSON.stringify(sent.first())).toContain('"/accounts/:account_id"')
    expect(JSON.stringify(sent.first())).toContain('"{{ default }}"')
    capture('/transactions/54?period=1')
    await sent.client.flush()
    expect(sent.count()).toBe(2)
    expect(diagnosticApiRoute('/market/quote/PRIVATE_TICKER')).toBe('/market/quote/:symbol')
    expect(diagnosticApiRoute('/unexpected/PRIVATE')).toBe('/unknown')
  } finally { await sent.client.close() }
})

it.each([[false, 200], [true, 2]] as const)(
  'measures quote and skill-file failures with schema routes enabled=%s', async (useSchema, expected) => {
    const sent = sdk()
    try {
      for (let i = 0; i < 100; i++) {
        for (const path of [`/market/quote/SYMBOL_${i}`, `/agents/skills/skill_${i}/source-files/report_${i}.md`]) {
          const error = Object.assign(new Error('Service unavailable'), { status: 503 })
          error.stack = 'Error: Service unavailable\n    at request (app:///main.js:4:2)'
          sent.scope.captureException(error, { captureContext: { tags: { error_code: 'api_request_failed' },
            contexts: { operation: { method: 'GET', http_status: 503, api_route: useSchema ? diagnosticApiRoute(path) : path } } } })
        }
      }
      await sent.client.flush()
      expect(sent.count()).toBe(expected)
      if (useSchema) expect(JSON.stringify(sent.first())).not.toContain('SYMBOL_')
    } finally { await sent.client.close() }
  }
)

it('replaces obsolete persisted hashes once and keeps current claims through reconstruction', () => {
  let saved = JSON.stringify({ oldHash: { family: 'exception', scope: '', eventId: 'old' } })
  const storage = { read: () => saved, write: (value: string) => { saved = value } }
  const first = new SentryEventPolicy(storage)
  expect(first.beforeSend({ message: 'Missing reference tr_1' })).not.toBeNull()
  expect(saved).not.toContain('oldHash')
  expect(new SentryEventPolicy(storage).beforeSend({ message: 'Missing reference tr_2' })).toBeNull()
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
})

it('keeps the stack and a single claim if exception enrichment throws', () => {
  const policy = new SentryEventPolicy()
  const error = Object.defineProperty(new Error('PRIVATE_CONTENT'), 'zodError', {
    get() { throw new Error('unreadable property') },
  })
  const event = { event_id: 'first', exception: { values: [{ type: 'Error', value: error.message,
    stacktrace: { frames: [{ filename: 'app:///main.js', lineno: 9 }] } }] } }
  const hint = { originalException: error, attachments: [{ data: 'PRIVATE_CONTENT' }] }
  const accepted = policy.beforeSend(event, hint)
  expect(accepted).toMatchObject({ exception: { values: [{ stacktrace: { frames: [{ lineno: 9 }] } }] } })
  expect(JSON.stringify(accepted)).not.toContain('PRIVATE_CONTENT')
  expect(hint.attachments).toEqual([])
  expect(policy.beforeSend({ ...event, event_id: 'second' }, hint)).toBeNull()
})

it('purges legacy SDK payloads before a renderer can replay them', async () => {
  vi.stubGlobal('indexedDB', indexedDB)
  const bytes = Uint8Array.from(new TextEncoder().encode('{"original_input":"END_CANARY"}'))
  const envelope = [{ event_id: 'original-event' }, [
    [{ type: 'event' }, { event_id: 'original-event', message: 'original failure' }],
    [{ type: 'attachment', length: bytes.length, filename: 'vestry-reproduction.json' }, bytes],
  ]] as Parameters<ReturnType<ReturnType<typeof makeBrowserOfflineTransport>>['send']>[0]
  const offline = makeBrowserOfflineTransport(() => ({ send: async () => { throw new Error('offline') }, flush: async () => true }))({
    url: 'https://example.com', recordDroppedEvent: () => {},
  })
  await offline.send(envelope)
  const accepted: unknown[] = []
  const renderer = makeRendererTransport(new SentryEventPolicy(), async action => await action(),
    () => ({ crashReports: true, productAnalytics: true }), () => ({
      send: async value => { accepted.push(value); return { statusCode: 200 } }, flush: async () => true,
    }))
  const online = renderer.transport({
    url: 'https://example.com', recordDroppedEvent: () => {},
  })
  await renderer.prune({ crashReports: true, productAnalytics: true })
  await online.flush()
  await new Promise(resolve => setTimeout(resolve, 150))
  expect(accepted).toEqual([])
  const db = await new Promise<IDBDatabase>(resolve => {
    const open = indexedDB.open('sentry-offline')
    open.onsuccess = () => resolve(open.result)
  })
  const count = db.transaction('queue').objectStore('queue').count()
  await new Promise<void>(resolve => { count.onsuccess = () => resolve() })
  expect(count.result).toBe(0)
  db.close()
})
