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
  parseDiagnosticUser,
} from '../../../packages/telemetry/sentry'

describe('real Sentry envelopes', () => {
  it.each([
    [true, 1],
    [false, 3],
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
      const observerNoise = 'ResizeObserver loop completed with undelivered notifications.'
      const scriptNoise = 'Script error.'
      const defect = new TypeError('ResizeObserver could not render the chat timeline')
      defect.stack = `TypeError: ${defect.message}\n    at renderTimeline (app:///renderer.js:18:3)`
      scope.captureException(new Error(observerNoise))
      scope.captureException(new Error(scriptNoise))
      scope.captureException(defect)
      await client.flush()
      expect(events).toHaveLength(expected)
      const payloads = JSON.stringify(events)
      expect(payloads.includes(observerNoise)).toBe(!filter)
      expect(payloads.includes(scriptNoise)).toBe(!filter)
      expect(payloads).toContain(defect.message)
      expect(payloads).toContain('renderTimeline')
      await client.close()
    }
  )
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
    expect(items.map(([header]) => header.type)).toEqual(['event'])
    expect(items[0][1]).toMatchObject({
      user: { id: 'account-a' }, contexts: { operation: { request_id: 'request-1' } },
      exception: { values: [{ type: 'Error', value: 'rate_limited', stacktrace: { frames: expect.any(Array) } }] },
      breadcrumbs: [{ message: 'proposal.approve' }],
    })
    expect(JSON.stringify(envelopes)).not.toMatch(/sk-secret-value|ATTACHMENT_CONTENT|quota_exceeded/)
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
