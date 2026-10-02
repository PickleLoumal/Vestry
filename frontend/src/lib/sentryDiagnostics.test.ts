import { BrowserClient, Scope, defaultStackParser, dedupeIntegration } from '@sentry/react'
import { describe, expect, it } from 'vitest'
import { scrubSentryEvent } from '../../../packages/telemetry/sentry'

describe('real Sentry envelopes', () => {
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
        scrubSentryEvent(
          event as unknown as Record<string, unknown>,
          hint
        ) as unknown as typeof event,
    })
    const scope = new Scope()
    scope.setClient(client)
    scope.setUser({ id: 'account-a', username: 'Alice' })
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
    const event = items[0][1]
    expect(event).toMatchObject({
      user: { id: 'account-a', username: 'Alice' },
      contexts: {
        operation: { componentStack: 'ProposalReviewCard' },
        exception_details: { exceptions: [{ api_error: { error: { code: 'quota_exceeded' } } }] },
      },
      breadcrumbs: [{ message: 'proposal.approve' }],
      exception: { values: [{ value: expect.stringContaining('Model quota exhausted') }] },
    })
    expect(JSON.stringify(event)).not.toContain('sk-secret-value')
    expect(JSON.stringify(envelopes)).not.toContain('ATTACHMENT_CONTENT')
    await client.close()
  })
})
