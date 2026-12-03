import { BrowserClient, Scope, createTransport, defaultStackParser, logger, metrics, withScope } from '@sentry/react'
import { parseEnvelope, type BaseTransportOptions, type Envelope, type SerializedMetricContainer } from '@sentry/core/browser'
import { expect, it } from 'vitest'
import { SentryEventPolicy } from '../../../packages/telemetry/sentry-event-policy'
import { prepareRendererMetric, sanitizeRendererMetrics } from './sentryMetrics'
import { makeRendererTransport } from './sentryTransport'

it.each(['SDK defaults', 'beforeSendMetric only', 'renderer transport'])('serializes product metrics with %s', async mode => {
  const requests: Envelope[] = []
  const network = (options: BaseTransportOptions) => createTransport(options, async ({ body }) => {
    requests.push(parseEnvelope(body))
    return { statusCode: 200 }
  })
  const renderer = makeRendererTransport(new SentryEventPolicy(), async action => await action(),
    () => ({ crashReports: true, productAnalytics: true }), network)
  const client = new BrowserClient({
    dsn: 'https://public@example.com/1', integrations: [], stackParser: defaultStackParser,
    sendDefaultPii: false, sendClientReports: false, enableLogs: true,
    beforeSendMetric: mode === 'SDK defaults' ? undefined : prepareRendererMetric,
    transport: mode === 'renderer transport' ? renderer.transport : network,
  })
  client.init()
  const scope = new Scope()
  scope.setClient(client)
  scope.setUser({ id: 'account-private', username: 'private-name', email: 'private@example.test' })
  scope.setAttribute('run_id', 'run-private')
  scope.setAttribute('result', 'private-scope-value')
  const trace = '1234567890abcdef1234567890abcdef'
  scope.setPropagationContext({ traceId: trace })
  metrics.count('vestry.product.event', 1, { scope, attributes: { event_name: 'chat_run_completed', result: 'completed' } })
  metrics.count('vestry.product.event', 1, { scope, attributes: { event_name: 'feedback_opened' } })
  metrics.distribution('vestry.ai.run.input_tokens', 1200, { scope, unit: 'none', attributes: { event_name: 'chat_run_completed' } })
  scope.captureException(new Error('original exception'))
  withScope(scope, () => logger.info('original log'))
  await client.flush(1000)
  await client.close(1000)

  const items = requests.flatMap(([, items]) => [...items])
  const samples = (items.find(([header]) => header.type === 'trace_metric')![1] as SerializedMetricContainer).items
  expect(samples).toHaveLength(mode === 'SDK defaults' ? 3 : 2)
  expect(samples[0].attributes?.result?.value).toBe('completed')
  expect(samples.some(sample => sample.name === 'vestry.ai.run.input_tokens')).toBe(mode === 'SDK defaults')
  const serialized = JSON.stringify(samples)
  expect(serialized.includes('account-private')).toBe(mode === 'SDK defaults')
  expect(serialized.includes('private@example.test')).toBe(mode === 'SDK defaults')
  expect(serialized.includes('private-name')).toBe(mode === 'SDK defaults')
  expect(serialized.includes('run-private')).toBe(mode !== 'renderer transport')
  expect(serialized.includes('private-scope-value')).toBe(mode !== 'renderer transport')
  expect(serialized.includes(trace)).toBe(mode !== 'renderer transport')
  if (mode === 'renderer transport') {
    expect(samples[0].trace_id).toMatch(/^[a-f0-9]{32}$/)
    expect(samples[0].trace_id).not.toBe(samples[1].trace_id)
    expect(samples[1].attributes).not.toHaveProperty('result')
    expect(serialized).not.toContain('vestry.metric_dimensions')
  }
  const diagnostic = items.find(([header]) => header.type === 'event')![1]
  expect(diagnostic).toMatchObject({ user: { id: 'account-private', username: 'private-name' } })
  const log = items.find(([header]) => header.type === 'log')
  if (mode === 'renderer transport') expect(log).toBeUndefined()
  else expect(JSON.stringify(log)).toContain('account-private')
})

it('discards unreviewed direct metrics without changing another envelope item', () => {
  const metric = {
    name: 'vestry.ai.run.input_tokens', type: 'distribution', timestamp: 1, value: 3,
    trace_id: 'a'.repeat(32), span_id: 'b'.repeat(16), attributes: {
      'user.id': { type: 'string', value: 'account-private' },
      run_id: { type: 'string', value: 'run-private' },
      event_name: { type: 'string', value: 'chat_run_completed' },
    },
  }
  const event = { user: { id: 'account-private' } }
  const envelope = [{}, [[{ type: 'event' }, event], [{ type: 'trace_metric' }, { items: [metric] }]]] as unknown as Envelope
  sanitizeRendererMetrics(envelope)
  expect(envelope[1]).toEqual([[{ type: 'event' }, event]])
  expect(event.user.id).toBe('account-private')
})
