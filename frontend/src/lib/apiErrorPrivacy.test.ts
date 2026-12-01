import { BrowserClient, Scope, createTransport, defaultStackParser } from '@sentry/react'
import { IDBFactory } from 'fake-indexeddb'
import { afterEach, expect, it, vi } from 'vitest'
import { customFetch } from '@/shared/api/fetcher'
import { SentryEventPolicy } from '../../../packages/telemetry/sentry-event-policy'
import { makeRendererTransport } from './sentryTransport'

const report = vi.hoisted(() => vi.fn())
vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: report }))
vi.mock('@/lib/supabaseClient', () => ({ getSupabaseAccessToken: async () => null }))
afterEach(() => vi.unstubAllGlobals())

it('keeps uploaded bytes, echoed errors and headers outside the network and offline queue', async () => {
  const dbFactory = new IDBFactory()
  vi.stubGlobal('indexedDB', dbFactory)
  const marker = 'FINANCIAL_CANARY_734'
  const file = new File([marker], marker + '.csv', { type: 'text/csv' })
  const read = vi.spyOn(file, 'arrayBuffer')
  const data = new FormData()
  data.append('file', file)
  data.append('memo', marker)
  vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ detail: marker }), {
    status: 500, headers: { 'x-error-detail': marker },
  }))
  let connected = false
  const packets: string[] = []
  const policy = new SentryEventPolicy()
  const transport = makeRendererTransport(policy, async action => await action(),
    () => ({ crashReports: true, productAnalytics: false }), options => createTransport(options, async ({ body }) => {
      packets.push(typeof body === 'string' ? body : new TextDecoder().decode(body))
      if (!connected) throw new Error('offline')
      return { statusCode: 200 }
    }))
  const client = new BrowserClient({
    dsn: 'https://public@example.invalid/1', stackParser: defaultStackParser, integrations: [],
    sendClientReports: false, transport: transport.transport,
    beforeSend: (event, hint) => policy.beforeSend(event as unknown as Record<string, unknown>, hint) as typeof event | null,
  })
  const scope = new Scope()
  scope.setClient(client)
  report.mockImplementation((error, code, operation) =>
    scope.captureException(error, { captureContext: { tags: { error_code: code }, contexts: { operation } } }))
  try {
    await expect(customFetch('/imports?filename=' + marker, { method: 'POST', body: data })).rejects.toThrow(marker)
    await client.flush(1000)
    expect(read).not.toHaveBeenCalled()
    const open = dbFactory.open('sentry-offline')
    const db = await new Promise<IDBDatabase>(resolve => { open.onsuccess = () => resolve(open.result) })
    const rows = db.transaction('queue').objectStore('queue').getAll()
    await new Promise<void>(resolve => { rows.onsuccess = () => resolve() })
    expect(rows.result).toHaveLength(1)
    const serialized = rows.result[0].body
    expect(typeof serialized === 'string' ? serialized : new TextDecoder().decode(serialized)).not.toContain(marker)
    db.close()
    connected = true
    await client.getTransport()!.flush()
    await vi.waitFor(() => expect(packets).toHaveLength(2))
    for (const packet of packets) {
      expect(packet).not.toContain(marker)
      expect(packet).not.toContain('"type":"attachment"')
      expect(packet).toContain('"stacktrace"')
      expect(packet).toContain('upstream_server_error')
      expect(packet).toContain('"http_status":500')
      expect(packet).toContain('"fingerprint":["{{ default }}","/imports","POST","response_body","500"]')
    }
  } finally {
    await client.close(100)
  }
})
