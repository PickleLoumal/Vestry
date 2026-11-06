import { test } from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate } from 'node:timers/promises'
import { createGateway } from '../src/index.js'

class Socket extends EventTarget {
  sent = []
  closed = false
  accepted = false
  accept() { this.accepted = true }
  send(data) { assert.equal(this.closed, false); this.sent.push(JSON.parse(data)) }
  close(code = 1000, reason = '') {
    if (this.closed) return
    this.closed = true
    this.closeCode = code
    this.closeReason = reason
    const event = new Event('close')
    Object.assign(event, { code, reason })
    this.dispatchEvent(event)
  }
  message(value) {
    this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(value) }))
  }
}

async function setup({ allowed = true, upstreamStatus = 101, authenticatedUser = 'verified-user', allowedUserIds, limiter } = {}) {
  const client = new Socket(), server = new Socket(), remote = new Socket()
  const calls = [], limits = []
  const route = {
    baseUrl: 'https://gateway.ai.cloudflare.com/v1/account/gateway/openai/',
    endpoints: { responses: 'responses' }, models: ['model-a'],
    keyHeader: 'authorization', keySecret: 'OPENAI_KEY', maxOutputTokens: 100,
  }
  const app = createGateway({
    authenticate: async () => authenticatedUser,
    upstreamFetch: async (url, init) => {
      calls.push({ url, ...init })
      return { status: upstreamStatus, headers: new Headers({ 'retry-after': '30' }), webSocket: upstreamStatus === 101 ? remote : null }
    },
    webSocketPair: () => ({ 0: client, 1: server }),
    upgradeResponse: () => new Response(null, { headers: { 'x-test-upgraded': 'true' } }),
  })
  const response = await app.fetch(new Request('https://inference.example/v1/inference/openai/responses', {
    headers: {
      authorization: 'Bearer actor-token', upgrade: 'websocket',
      'x-vestry-session-id': 'session', 'x-vestry-username': 'Alice',
      'cf-aig-metadata': '{"user_id":"spoof"}',
    },
  }), {
    PROVIDER_ROUTES: { openai: route }, OPENAI_KEY: 'provider-key', CF_AIG_TOKEN: 'analytics-key',
    ALLOWED_USER_IDS: allowedUserIds,
    USER_RATE_LIMIT: { limit: async (value) => { limits.push(value); return limiter ? limiter() : { success: allowed } } },
  })
  return { response, calls, limits, server, remote }
}

test('upgrade preserves authenticated attribution and connection-local incremental continuation', async () => {
  const { response, calls, limits, server, remote } = await setup()
  assert.equal(response.headers.get('x-test-upgraded'), 'true')
  assert.equal(calls[0].method, 'GET')
  assert.equal(calls[0].url, 'https://gateway.ai.cloudflare.com/v1/account/gateway/openai/responses')
  assert.equal(calls[0].headers.authorization, 'Bearer provider-key')
  assert.equal(calls[0].headers['OpenAI-Beta'], 'responses_websockets=2026-02-06')
  assert.equal(calls[0].headers['cf-aig-authorization'], 'Bearer analytics-key')
  assert.deepEqual(JSON.parse(calls[0].headers['cf-aig-metadata']), {
    user_id: 'verified-user', operation: 'responses', session_id: 'session', username: 'Alice',
  })
  assert.equal(server.accepted && remote.accepted, true)
  server.message({ type: 'response.create', model: 'model-a', input: ['first'], store: true })
  await setImmediate()
  assert.equal(remote.sent[0].store, false)
  assert.equal(remote.sent[0].max_output_tokens, 100)
  const terminal = { type: 'response.completed', response: { id: 'response-1', usage: { input_tokens: 12 } } }
  remote.message(terminal)
  assert.deepEqual(server.sent[0], terminal)
  server.message({ type: 'response.create', model: 'model-a', input: ['suffix'], previous_response_id: 'response-1' })
  await setImmediate()
  assert.equal(remote.sent[1].previous_response_id, 'response-1')
  assert.deepEqual(remote.sent[1].input, ['suffix'])
  assert.deepEqual(limits, [{ key: 'verified-user' }, { key: 'verified-user' }])
  server.close()
  assert.equal(remote.closed, true)
})

test('connection cannot adopt another actor response or bypass per-request policy', async () => {
  const { server, remote } = await setup()
  for (const [extra, code] of [
    [{ previous_response_id: 'other-response' }, 'previous_response_not_found'],
    [{ model: 'disallowed' }, 'model_not_enabled'],
    [{ max_output_tokens: 101 }, 'output_limit_exceeded'],
    [{ background: true }, 'local_history_required'],
    [{ conversation: 'other-conversation' }, 'local_history_required'],
  ]) {
    server.message({ type: 'response.create', model: 'model-a', input: [], ...extra })
    await setImmediate()
    assert.equal(server.sent.at(-1).error.code, code)
  }
  assert.equal(remote.sent.length, 0)
})

test('rate limits apply to response creates, and concurrent creates are not forwarded', async () => {
  const blocked = await setup({ allowed: false })
  blocked.server.message({ type: 'response.create', model: 'model-a', input: [] })
  await setImmediate()
  assert.equal(blocked.server.sent[0].status, 429)
  assert.equal(blocked.server.sent[0].retry_after, 60)
  assert.equal(blocked.remote.sent.length, 0)
  const active = await setup()
  active.server.message({ type: 'response.create', model: 'model-a', input: [] })
  active.server.message({ type: 'response.create', model: 'model-a', input: [] })
  await setImmediate()
  assert.equal(active.remote.sent.length, 1)
  assert.equal(active.server.sent[0].error.code, 'response_in_progress')
})

test('failed upgrades retain auth/rate/unsupported statuses for the transport owner', async () => {
  for (const status of [401, 403, 405, 426, 429, 502]) {
    const { response, server } = await setup({ upstreamStatus: status })
    assert.equal(response.status, status)
    assert.equal(response.headers.get('retry-after'), '30')
    assert.equal(server.accepted, false)
  }
})


test('upgrade cannot bypass JWT or account admission', async () => {
  for (const [options, expected] of [
    [{ authenticatedUser: null }, 401],
    [{ authenticatedUser: 'another-user', allowedUserIds: 'verified-user' }, 403],
  ]) {
    const result = await setup(options)
    assert.equal(result.response.status, expected)
    assert.equal(result.calls.length, 0)
    assert.equal(result.server.accepted, false)
  }
})

test('only the latest completed response on this connection can be continued', async () => {
  const { server, remote } = await setup()
  for (const id of ['r1', 'r2']) {
    server.message({ type: 'response.create', model: 'model-a', input: [] })
    await setImmediate()
    remote.message({ type: 'response.completed', response: { id } })
  }
  server.message({ type: 'response.create', model: 'model-a', input: [], previous_response_id: 'r1' })
  await setImmediate()
  assert.equal(server.sent.at(-1).error.code, 'previous_response_not_found')
  assert.equal(remote.sent.length, 2)
  const other = await setup()
  other.server.message({ type: 'response.create', model: 'model-a', input: [], previous_response_id: 'r2' })
  await setImmediate()
  assert.equal(other.server.sent.at(-1).error.code, 'previous_response_not_found')
  assert.equal(other.remote.sent.length, 0)
})

test('provider failure releases the active request without fabricating completion', async () => {
  for (const type of ['response.failed', 'response.incomplete', 'error']) {
    const { server, remote } = await setup()
    server.message({ type: 'response.create', model: 'model-a', input: [] })
    await setImmediate()
    remote.message({ type, error: { code: 'failed' } })
    server.message({ type: 'response.create', model: 'model-a', input: ['retry'] })
    await setImmediate()
    assert.equal(remote.sent.length, 2)
    assert.equal(server.sent[0].type, type)
  }
})

test('closing either peer tears down both and a pending rate admission cannot send', async () => {
  let release
  const pending = await setup({ limiter: () => new Promise(resolve => { release = resolve }) })
  pending.server.message({ type: 'response.create', model: 'model-a', input: [] })
  pending.server.close()
  release({ success: true })
  await setImmediate()
  assert.equal(pending.remote.closed, true)
  assert.equal(pending.remote.sent.length, 0)
  const peer = await setup()
  peer.remote.close()
  assert.equal(peer.server.closed, true)
})


test('upstream close preserves restart information and maps unsendable local codes', async () => {
  for (const [received, sent] of [[1012, 1012], [1013, 1013], [1006, 1011]]) {
    const { server, remote } = await setup()
    remote.close(received, 'restart')
    assert.equal(server.closeCode, sent)
    assert.equal(server.closeReason, 'restart')
  }
})
