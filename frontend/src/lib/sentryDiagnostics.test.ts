import {
  BrowserClient,
  Scope,
  dedupeIntegration,
  defaultStackParser,
  eventFiltersIntegration,
} from '@sentry/react'
import { describe, expect, it, vi } from 'vitest'
import {
  enrichSentryEvent,
  diagnosticValue,
  DIAGNOSTIC_MAX_BYTES,
  parseDiagnosticUser,
  requestBodyDiagnostics,
} from '../../../packages/telemetry/sentry'

describe('real Sentry envelopes', () => {
  it.each([
    [true, 0],
    [false, 1],
  ] as const)(
    'SDK error-filter ablation: enabled=%s retains %s errors',
    async (filter, expected) => {
      const events: unknown[] = []
      const client = new BrowserClient({
        dsn: 'https://public@example.com/1',
        stackParser: defaultStackParser,
        integrations: filter ? [eventFiltersIntegration()] : [],
        sendClientReports: false,
        transport: () => ({
          send: async (envelope) => {
            events.push(envelope)
            return { statusCode: 200 }
          },
          flush: async () => true,
        }),
      })
      client.init()
      const scope = new Scope()
      scope.setClient(client)
      scope.captureException(
        new Error('ResizeObserver loop completed with undelivered notifications.')
      )
      await client.flush()
      expect(events).toHaveLength(expected)
      await client.close()
    }
  )
  it('retains duplicate multipart fields and exact uploaded bytes as SDK attachments', async () => {
    const data = new FormData()
    data.append('category', 'one')
    data.append('category', 'two')
    data.append('file', new Blob(['原始 CSV\nBODY_CANARY'], { type: 'text/csv' }), 'ledger.csv')
    const file = data.get('file') as File
    // jsdom has FileReader but lacks Chromium's Blob.arrayBuffer method.
    Object.defineProperty(file, 'arrayBuffer', {
      value: () =>
        new Promise((resolve) => {
          const reader = new FileReader()
          reader.onload = () => resolve(reader.result)
          reader.readAsArrayBuffer(file)
        }),
    })
    const result = await requestBodyDiagnostics(data)
    expect((result.body as unknown[]).slice(0, 2)).toEqual([
      ['category', 'one'],
      ['category', 'two'],
    ])
    expect(result.attachments[0].filename).toBe('request-0-ledger.csv')
    expect(new TextDecoder().decode(result.attachments[0].data)).toBe('原始 CSV\nBODY_CANARY')
  })
  it('keeps deep context and error identity while bounding large diagnostic attachments', async () => {
    const envelopes: unknown[] = []
    const client = new BrowserClient({
      dsn: 'https://public@example.com/1',
      stackParser: defaultStackParser,
      integrations: [],
      normalizeDepth: 3,
      maxValueLength: 16384,
      beforeSend: (event, hint) =>
        enrichSentryEvent(
          event as unknown as Record<string, unknown>,
          hint
        ) as unknown as typeof event,
      transport: () => ({
        send: async (envelope) => {
          envelopes.push(envelope)
          return { statusCode: 200 }
        },
        flush: async () => true,
      }),
    })
    const scope = new Scope()
    scope.setClient(client)
    const body = { details: `${'原始证据'.repeat(100000)}FINAL_CANARY` }
    const child = Object.assign(new Error('Provider failed'), {
      status: 429,
      provider: 'typesafe',
      model: 'jev-1.13.0',
      body,
    })
    scope.captureException(new AggregateError([child], 'Suggestion task failed'), {
      captureContext: {
        contexts: {
          operation: { request_headers: { Authorization: 'Bearer SESSION_CANARY' }, request_id: 'request-large', a: { b: { c: { input: 'DEEP_CANARY' } } } },
        },
      },
    })
    await client.flush()
    const [, items] = envelopes[0] as [unknown, [{ type: string }, unknown][]]
    const event = items.find(([header]) => header.type === 'event')?.[1] as Record<string, unknown>
    const attachment = items.find(([header]) => header.type === 'attachment')?.[1] as Uint8Array
    const diagnostic = JSON.parse(new TextDecoder().decode(attachment))
    expect(diagnostic.operation.a.b.c.input).toBe('DEEP_CANARY')
    expect(diagnostic.operation.request_headers.Authorization).toBe('[Filtered]')
    expect(JSON.stringify(event)).not.toContain('SESSION_CANARY')
    expect(new TextDecoder().decode(attachment)).not.toContain('SESSION_CANARY')
    expect(diagnostic.exception_details.exceptions[0].api_error.details).toContain('原始证据')
    expect(diagnostic.exception_details.exceptions[0].api_error.details).toContain('[Diagnostic truncated]')
    expect(attachment.byteLength).toBeLessThanOrEqual(DIAGNOSTIC_MAX_BYTES)
    expect(new TextDecoder().decode(attachment)).not.toContain('FINAL_CANARY')
    expect(event.tags).toMatchObject({
      provider: 'typesafe',
      model: 'jev-1.13.0',
      http_status: 429,
    })
    expect(JSON.stringify(event).length).toBeLessThan(1024 * 1024)
    await client.close()
  })
  it('bounds deep/shared graphs without invoking accessors or recursively reporting failures', () => {
    let graph: unknown = { text: 'x'.repeat(1000000) }
    for (let depth = 0; depth < 30; depth += 1) graph = { left: graph, right: graph }
    const normalized = diagnosticValue(graph)
    expect(JSON.stringify(normalized).length).toBeLessThan(DIAGNOSTIC_MAX_BYTES)
    const getter = vi.fn(() => { throw new Error('unsafe getter') })
    const input = Object.defineProperty({}, 'unsafe', { enumerable: true, get: getter })
    expect(diagnosticValue(input)).toEqual({ unsafe: '[Accessor]' })
    expect(getter).not.toHaveBeenCalled()
    const proxy = new Proxy({}, { ownKeys: () => { throw new Error('unsafe proxy') } })
    expect(() => enrichSentryEvent({}, { originalException: proxy })).not.toThrow()
  })
  it('does not allocate oversized uploaded inputs for diagnostics', async () => {
    const blob = new Blob(['x'.repeat(DIAGNOSTIC_MAX_BYTES + 1)])
    const read = vi.fn(() => { throw new Error('must not read') })
    Object.defineProperty(blob, 'arrayBuffer', { value: read })
    const result = await requestBodyDiagnostics(blob)
    expect(read).not.toHaveBeenCalled()
    expect(result.attachments).toEqual([])
    expect(result.body).toMatchObject({ diagnostic_truncated: true, bytes: blob.size })
  })
  it.each([
    [true, 1],
    [false, 2],
  ] as const)(
    'dedup ablation: enabled=%s retains %s separate failures',
    async (dedupe, expected) => {
      const events: unknown[] = []
      const client = new BrowserClient({
        dsn: 'https://public@example.com/1',
        stackParser: defaultStackParser,
        integrations: dedupe ? [dedupeIntegration()] : [],
        transport: () => ({
          send: async (envelope) => {
            events.push(envelope)
            return { statusCode: 200 }
          },
          flush: async () => true,
        }),
        sendClientReports: false,
      })
      client.init()
      const scope = new Scope()
      scope.setClient(client)
      for (const requestId of ['first', 'second']) {
        scope.setContext('operation', { request_id: requestId })
        const error = new Error('Same failure, distinct invocation')
        error.stack =
          'Error: Same failure, distinct invocation\n    at invoke (http://localhost/app.js:10:2)'
        scope.captureException(error)
      }
      await client.flush()
      expect(events).toHaveLength(expected)
      await client.close()
    }
  )
  it('preserves identity, cause, breadcrumbs and component context after SDK processing', async () => {
    const envelopes: unknown[] = []
    const client = new BrowserClient({
      dsn: 'https://public@example.com/1',
      stackParser: defaultStackParser,
      integrations: [],
      transport: () => ({
        send: async (envelope) => {
          envelopes.push(envelope)
          return { statusCode: 200 }
        },
        flush: async () => true,
      }),
      sendClientReports: false,
      beforeSend: (event, hint) =>
        enrichSentryEvent(
          event as unknown as Record<string, unknown>,
          hint
        ) as unknown as typeof event,
    })
    const scope = new Scope()
    scope.setClient(client)
    scope.setUser({ id: 'account-a', username: 'alice', name: 'Alice Chen' })
    scope.addBreadcrumb({
      category: 'vestry',
      message: 'proposal.approve',
      data: { stage: 'ledger_posting' },
    })
    scope.setContext('operation', { componentStack: 'ProposalReviewCard', request_id: 'request-1' })
    scope.addAttachment({ filename: 'private.csv', data: 'ATTACHMENT_CONTENT' })
    const error = Object.assign(new Error('Model quota exhausted; api_key=sk-secret-value'), {
      status: 429,
      body: { error: { code: 'quota_exceeded' } },
    })
    scope.captureException(error)
    await client.flush()
    expect(envelopes).toHaveLength(1)
    const [, items] = envelopes[0] as [unknown, [{ type: string }, Record<string, unknown>][]]
    expect(items.map(([header]) => header.type)).toEqual(['event', 'attachment'])
    const event = items[0][1]
    expect(event).toMatchObject({
      user: { id: 'account-a', username: 'alice', name: 'Alice Chen' },
      contexts: {
        operation: { componentStack: 'ProposalReviewCard' },
        exception_details: { exceptions: [{ api_error: { error: { code: 'quota_exceeded' } } }] },
      },
      breadcrumbs: [{ message: 'proposal.approve' }],
      exception: { values: [{ value: expect.stringContaining('Model quota exhausted') }] },
    })
    expect(JSON.stringify(event)).toContain('sk-secret-value')
    expect(new TextDecoder().decode(items[1][1] as unknown as Uint8Array)).toBe(
      'ATTACHMENT_CONTENT'
    )
    await client.close()
  })
})

describe('diagnostic identity IPC contract', () => {
  it('projects only account identity and supports logout', () => {
    expect(
      parseDiagnosticUser({
        id: 'account-a',
        username: 'alice',
        name: 'Alice Chen',
        token: 'must-not-cross',
      })
    ).toEqual({ id: 'account-a', username: 'alice', name: 'Alice Chen' })
    expect(parseDiagnosticUser(null)).toBeNull()
    expect(parseDiagnosticUser({ id: 'account-a', username: 'alice', name: '' })).toEqual({
      id: 'account-a',
      username: 'alice',
    })
  })

  it.each([
    undefined,
    [],
    'alice',
    {},
    { id: '', username: 'alice' },
    { id: 'account-a', username: 1 },
    { id: 'account-a', username: 'alice', name: {} },
  ])('rejects malformed IPC identity %j', (identity) => {
    expect(() => parseDiagnosticUser(identity)).toThrow('Invalid diagnostic user')
  })
})
