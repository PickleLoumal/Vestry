import { env, exports } from 'cloudflare:workers'
import { evictDurableObject, reset, runInDurableObject } from 'cloudflare:test'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { IDS, NAMES, digest, failureCode, validateBundle, verifySignature } from '../src/protocol.js'

const endpoint = 'https://prompts.example/runtime/prompts?contract_version=1&label=production'
const stub = () => env.PROMPTS.get(env.PROMPTS.idFromName('contract-1:production'))
let version, bad, network

beforeEach(() => {
  version = 1; bad = false
  network = vi.fn(async (input, init) => {
    // Exercise workerd's request option validation even with a mocked upstream.
    const request = new Request(input, init)
    const url = new URL(request.url)
    if (url.origin !== 'https://us.cloud.langfuse.com') throw new Error('Unmocked network')
    if (bad) return new Response('unavailable', { status: 503 })
    const name = decodeURIComponent(url.pathname.replace('/api/public/v2/prompts/', ''))
    expect(NAMES).toContain(name)
    expect(url.searchParams.get('label')).toBe('production')
    return Response.json({ name, version, type: 'text', prompt: `Specific qualitative guidance v${version}.`, config: { vestry_contract: 1 }, labels: ['production'] })
  })
  vi.stubGlobal('fetch', network)
})
afterEach(async () => { await reset(); vi.unstubAllGlobals() })

it('serves only the compatible allowlist and uses conditional GET', async () => {
  const response = await exports.default.fetch(endpoint)
  expect(response.status).toBe(200)
  const bundle = await response.json()
  expect(bundle.prompts.map(p => p.prompt_id)).toEqual(IDS)
  expect(network).toHaveBeenCalledTimes(3)
  expect(response.headers.get('ETag')).toBe(`"${await digest(JSON.stringify(bundle))}"`)
  const unchanged = await exports.default.fetch(endpoint, { headers: { 'If-None-Match': response.headers.get('ETag') } })
  expect(unchanged.status).toBe(304)
  expect(network).toHaveBeenCalledTimes(3)
  expect((await exports.default.fetch(endpoint.replace('contract_version=1', 'contract_version=2'))).status).toBe(409)
  expect((await exports.default.fetch('https://prompts.example/arbitrary-secret')).status).toBe(404)
})

it('preserves a verified release across eviction and outage and accepts rollback', async () => {
  version = 2
  expect((await (await exports.default.fetch(endpoint)).json()).prompts[0].version).toBe(2)
  await evictDurableObject(stub())
  bad = true
  expect(await stub().refresh()).toBe(false)
  const cached = await exports.default.fetch(endpoint)
  expect(cached.headers.get('X-Prompt-Source-State')).toBe('stale')
  expect((await cached.json()).prompts[0].version).toBe(2)
  bad = false; version = 1
  expect(await stub().refresh()).toBe(true)
  const rolled = await exports.default.fetch(endpoint)
  expect((await rolled.json()).prompts[0].version).toBe(1)
  expect(rolled.headers.get('X-Prompt-Source-State')).toBe('current')
})

it('notifies subscribers on changes and after hibernation', async () => {
  const response = await exports.default.fetch(endpoint.replace('/prompts?', '/prompts/events?'), { headers: { Upgrade: 'websocket' } })
  expect(response.status).toBe(101)
  const socket = response.webSocket
  const receive = () => new Promise(resolve => socket.addEventListener('message', event => resolve(JSON.parse(event.data)), { once: true }))
  const initial = receive()
  socket.accept()
  const first = await initial
  await evictDurableObject(stub())
  version = 2
  const changed = receive()
  expect(await stub().refresh()).toBe(true)
  const next = await changed
  expect(next.revision).not.toBe(first.revision)
  const current = await exports.default.fetch(endpoint)
  expect(current.headers.get('ETag')).toBe(`"${next.revision}"`)
  await current.body.cancel()
  socket.close(1000, 'Test complete')
})

async function signedEvent(timestamp = Math.floor(Date.now() / 1000)) {
  const body = JSON.stringify({ apiVersion: 'v1', type: 'prompt-version', action: 'updated', prompt: { name: NAMES[0], prompt: 'Never install event contents' } })
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode('webhook-test'), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign'])
  const raw = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(`${timestamp}.${body}`))
  const signature = [...new Uint8Array(raw)].map(v => v.toString(16).padStart(2, '0')).join('')
  return { body, headers: { 'x-langfuse-signature': `t=${timestamp},v1=${signature}` }, method: 'POST' }
}

it('verifies raw signatures, rejects replay and rereads current labels on duplicate events', async () => {
  const url = 'https://prompts.example/runtime/prompts/webhook'
  expect((await exports.default.fetch(url, { method: 'POST', body: '{}' })).status).toBe(401)
  const expired = await signedEvent(Math.floor(Date.now() / 1000) - 301)
  expect((await exports.default.fetch(url, expired)).status).toBe(401)
  const event = await signedEvent()
  expect((await exports.default.fetch(url, { ...event, body: event.body + ' ' })).status).toBe(401)
  expect((await exports.default.fetch(url, event)).status).toBe(202)
  version = 3
  expect((await exports.default.fetch(url, event)).status).toBe(202)
  const latest = await (await exports.default.fetch(endpoint)).json()
  expect(latest.prompts[0].version).toBe(3)
  expect(latest.prompts[0].text).not.toContain('Never install')
  bad = true
  expect((await exports.default.fetch(url, event)).status).toBe(503)
})

it('does not activate incompatible variables or partially fetched releases', async () => {
  await (await exports.default.fetch(endpoint)).json()
  network.mockImplementation(async input => {
    const name = decodeURIComponent(new URL(input).pathname.replace('/api/public/v2/prompts/', ''))
    return Response.json({ name, version: 2, type: 'text', prompt: name === NAMES[0] ? '{{unknown}}' : 'New guidance', config: { vestry_contract: 1 }, labels: ['production'] })
  })
  expect(await stub().refresh()).toBe(false)
  expect((await (await exports.default.fetch(endpoint)).json()).prompts.every(p => p.version === 1)).toBe(true)
})

it('rejects a corrupted stored release after eviction', async () => {
  await (await exports.default.fetch(endpoint)).json()
  await runInDurableObject(stub(), async (_object, state) => {
    const record = await state.storage.get('release')
    record.bundle.prompts[0].text = 'tampered'
    await state.storage.put('release', record)
  })
  await evictDurableObject(stub())
  bad = true
  expect((await exports.default.fetch(endpoint)).status).toBe(503)
})

it('rejects malformed contract identities and signature envelopes', async () => {
  expect(() => validateBundle({ contract_version: true, label: 'production', prompts: [] }, 'production')).toThrow()
  expect(await verifySignature(new Uint8Array(), 'malformed', 'secret')).toBe(false)
})

it('retains actionable provider status without logging arbitrary error content', () => {
  expect(failureCode(new Error('upstream_http_401'))).toBe('upstream_http_401')
  expect(failureCode(new Error('https://secret@example.com/private'))).toBe('upstream_request_failed')
  expect(failureCode(new DOMException('private timeout detail', 'AbortError'))).toBe('upstream_timeout')
})

it('does not follow upstream redirects or replace the last verified release', async () => {
  await (await exports.default.fetch(endpoint)).json()
  network.mockImplementation(async (input, init) => {
    expect(new Request(input, init).redirect).toBe('manual')
    return new Response(null, { status: 302, headers: { Location: 'https://untrusted.example' } })
  })
  expect(await stub().refresh()).toBe(false)
  const response = await exports.default.fetch(endpoint)
  expect(response.headers.get('X-Prompt-Source-State')).toBe('stale')
  expect((await response.json()).prompts.every(p => p.version === 1)).toBe(true)
})
