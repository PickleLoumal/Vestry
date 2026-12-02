import { test } from 'node:test'
import assert from 'node:assert/strict'
import { generateKeyPair, exportJWK, SignJWT } from 'jose'
import { readFileSync } from 'node:fs'
import { createAuthenticator, createGateway } from '../src/index.js'

const user = '00000000-0000-0000-0000-000000000001'
const route = {
  baseUrl: 'https://api.openai.com/',
  models: ['model-a'],
  keySecret: 'MODEL_KEY',
  keyHeader: 'authorization',
  maxOutputTokens: 32000,
  endpoints: {
    responses: 'v1/responses',
    systemone: 'v1/systemone',
  },
}
const environment = () => ({
  SUPABASE_URL: 'https://auth.example',
  SUPABASE_AUDIENCE: 'authenticated',
  MODEL_KEY: 'provider-only',
  PROVIDER_ROUTES: JSON.stringify({
    openai: route,
    typesafe: route,
  }),
  USER_RATE_LIMIT: { limit: async () => ({ success: true }) },
})
const analyticsEnvironment = () => ({
  ...environment(),
  CF_AIG_TOKEN: 'gateway-only',
  PROVIDER_ROUTES: {
    openai: {
      ...route,
      baseUrl: 'https://gateway.ai.cloudflare.com/v1/account/vestry/openai/',
      endpoints: { responses: 'responses', 'chat-completions': 'chat/completions' },
    },
  },
})
const request = (
  body = { model: 'model-a', input: 'hello' },
  path = 'openai/responses',
  headers = {}
) =>
  new Request(`https://inference.example/v1/inference/${path}`, {
    method: 'POST',
    headers: { authorization: 'Bearer user-token', 'content-type': 'application/json', ...headers },
    body: JSON.stringify(body),
  })

test('validates real signatures, issuer, expiry and non-anonymous Supabase identity', async () => {
  const { publicKey, privateKey } = await generateKeyPair('ES256')
  const publicJwk = { ...(await exportJWK(publicKey)), kid: 'test', alg: 'ES256' }
  const authenticate = createAuthenticator(async () => Response.json({ keys: [publicJwk] }))
  const token = async (claims = {}, issuer = 'https://auth.example/auth/v1', expiry = '1h') =>
    new SignJWT({ role: 'authenticated', is_anonymous: false, ...claims })
      .setProtectedHeader({ alg: 'ES256', kid: 'test' })
      .setSubject(user)
      .setAudience('authenticated')
      .setIssuer(issuer)
      .setIssuedAt()
      .setExpirationTime(expiry)
      .sign(privateKey)
  const app = createGateway({ authenticate })
  for (const [jwt, status] of [
    [await token(), 200],
    [await token({ is_anonymous: true }), 401],
    [await token({}, 'https://evil.example/auth/v1'), 401],
    [await token({}, undefined, '-1h'), 401],
    ['invalid', 401],
    [await token({ role: 'anon' }), 401],
  ]) {
    const response = await app.fetch(
      new Request('https://inference.example/v1/models', {
        headers: { authorization: `Bearer ${jwt}` },
      }),
      environment()
    )
    assert.equal(response.status, status)
  }
})

test('JWKS outages do not masquerade as a user sign-in failure', async () => {
  const { privateKey } = await generateKeyPair('ES256')
  const jwt = await new SignJWT({ role: 'authenticated' })
    .setProtectedHeader({ alg: 'ES256', kid: 'test' })
    .setSubject(user).setAudience('authenticated')
    .setIssuer('https://auth.example/auth/v1').setIssuedAt()
    .setExpirationTime('1h').sign(privateKey)
  for (const fetchJwks of [
    async () => { throw new TypeError('fetch failed') },
    async () => new Response('unavailable', { status: 503 }),
    async () => new Response('invalid JSON'),
    async () => Response.json({ keys: 'invalid key set' }),
  ]) {
    const app = createGateway({ authenticate: createAuthenticator(fetchJwks) })
    const response = await app.fetch(new Request('https://inference.example/v1/models', {
      headers: { authorization: `Bearer ${jwt}` },
    }), environment())
    assert.equal(response.status, 503)
    assert.equal((await response.json()).error.code, 'service_unavailable')
  }
})

test('preserves Responses payload and streaming; strips client credentials and spoofed metadata', async () => {
  let captured, streamController
  const stream = new ReadableStream({
    start(controller) {
      streamController = controller
      controller.enqueue(new TextEncoder().encode('data: first\n\n'))
    },
  })
  const app = createGateway({
    authenticate: async () => user,
    upstreamFetch: async (url, init) => {
      captured = { url, ...init }
      return new Response(stream, {
        headers: { 'content-type': 'text/event-stream', 'set-cookie': 'private' },
      })
    },
  })
  const payload = {
    model: 'model-a',
    stream: true,
    input: [{ type: 'function_call_output', call_id: 'call-1', output: '{}' }],
    tools: [{ type: 'function', name: 'local' }],
  }
  const response = await app.fetch(
    request(payload, undefined, {
      'cf-aig-metadata': '{"user_id":"other"}',
      'x-api-key': 'stolen',
      cookie: 'local-cookie',
    }),
    environment()
  )
  assert.equal(response.status, 200)
  assert.equal(captured.url, 'https://api.openai.com/v1/responses')
  assert.equal(captured.headers.authorization, 'Bearer provider-only')
  assert.equal(captured.headers['cf-aig-authorization'], undefined)
  assert.equal(captured.headers['cf-aig-metadata'], undefined)
  assert.equal(captured.headers['cf-aig-collect-log-payload'], undefined)
  assert.equal(captured.headers['cf-aig-no-wholesale'], undefined)
  assert.equal(captured.headers.cookie, undefined)
  assert.equal(captured.headers['x-api-key'], undefined)
  assert.deepEqual(JSON.parse(captured.body), {
    ...payload,
    store: false,
    max_output_tokens: 32000,
  })
  assert.equal(response.headers.get('set-cookie'), null)
  const reader = response.body.getReader()
  assert.equal(new TextDecoder().decode((await reader.read()).value), 'data: first\n\n')
  streamController.close()
  assert.equal((await reader.read()).done, true)
})

test('rejects unauthorised models, remote history, oversized output and rate limits before spending', async () => {
  let calls = 0
  const app = createGateway({
    authenticate: async () => user,
    upstreamFetch: async () => {
      calls++
      return Response.json({})
    },
  })
  for (const [body, status] of [
    [{ model: 'other' }, 403],
    [{ model: 'model-a', previous_response_id: 'someone-elses-response' }, 400],
    [{ model: 'model-a', max_output_tokens: 32001 }, 400],
    [null, 400],
  ])
    assert.equal((await app.fetch(request(body), environment())).status, status)
  const env = environment()
  env.USER_RATE_LIMIT.limit = async () => ({ success: false })
  const limited = await app.fetch(request(), env)
  assert.equal(limited.status, 429)
  assert.equal(limited.headers.get('retry-after'), '60')
  env.ALLOWED_USER_IDS = 'another-user'
  assert.equal((await app.fetch(request(), env)).status, 403)
  assert.equal(calls, 0)
})

test('native TypeSafe has no chat protocol conversion; retired providers are unavailable', async () => {
  const calls = []
  const app = createGateway({
    authenticate: async () => user,
    upstreamFetch: async (url, init) => {
      calls.push({ url, ...init })
      return Response.json({ usage: {} })
    },
  })
  const payload = {
    model: 'model-a',
    state: { transactions: [] },
    questions: { category: { type: 'choice' } },
  }
  assert.equal((await app.fetch(request(payload, 'typesafe/systemone'), environment())).status, 200)
  assert.deepEqual(JSON.parse(calls[0].body), payload)
  for (const provider of ['gemini', 'glm', 'xai']) {
    assert.equal(
      (await app.fetch(request(payload, `${provider}/responses`), environment())).status,
      503
    )
  }
  assert.equal(calls.length, 1)
})

test('cancellation reaches upstream and errors retain retry information without redirects', async () => {
  const controller = new AbortController()
  let upstreamSignal
  const app = createGateway({
    authenticate: async () => user,
    upstreamFetch: async (_, init) => {
      upstreamSignal = init.signal
      return new Response('limited', { status: 429, headers: {
        'retry-after': '10',
        'x-ratelimit-limit-requests': '500',
        'x-ratelimit-remaining-tokens': '0',
        'x-ratelimit-reset-tokens': '30s',
        'set-cookie': 'private',
      } })
    },
  })
  const incoming = new Request(request(), { signal: controller.signal })
  const response = await app.fetch(incoming, environment())
  assert.equal(response.status, 429)
  assert.equal(response.headers.get('retry-after'), '10')
  assert.equal(response.headers.get('x-ratelimit-limit-requests'), '500')
  assert.equal(response.headers.get('x-ratelimit-remaining-tokens'), '0')
  assert.equal(response.headers.get('x-ratelimit-reset-tokens'), '30s')
  assert.equal(response.headers.get('set-cookie'), null)
  controller.abort()
  assert.equal(upstreamSignal.aborted, true)
  const redirect = createGateway({
    authenticate: async () => user,
    upstreamFetch: async () =>
      new Response(null, { status: 302, headers: { location: 'https://other.example' } }),
  })
  assert.equal((await redirect.fetch(request(), environment())).status, 502)
})

test('body limit and catalog never expose secrets', async () => {
  const app = createGateway({
    authenticate: async () => user,
    upstreamFetch: async () => {
      throw new Error('must not call')
    },
  })
  assert.equal(
    (
      await app.fetch(
        request({ model: 'model-a', input: 'x'.repeat(8 * 1024 * 1024) }),
        environment()
      )
    ).status,
    413
  )
  const catalog = await app.fetch(new Request('https://inference.example/v1/models'), environment())
  assert.deepEqual(await catalog.json(), {
    models: { openai: ['model-a'], typesafe: ['model-a'] },
  })
})

test('attributes each gateway stream to its authenticated user without storing payloads', async () => {
  const calls = []
  const usage = 'event: response.completed\ndata: {"response":{"usage":{"input_tokens":12,"output_tokens":3}}}\n\n'
  let signedInUser = user
  const app = createGateway({
    authenticate: async () => signedInUser,
    upstreamFetch: async (url, init) => {
      calls.push({ url, ...init })
      return new Response(usage, { headers: {
        'content-type': 'text/event-stream',
        'cf-aig-log-id': 'log-1',
        'cf-aig-request-id': 'request-1',
      } })
    },
  })
  for (const [id, username] of [
    [user, '用户甲'],
    ['00000000-0000-0000-0000-000000000002', '用户乙'],
  ]) {
    signedInUser = id
    const response = await app.fetch(request({ model: 'model-a', stream: true }, undefined, {
      'cf-aig-metadata': '{"user_id":"victim","cf.user_id":"victim"}',
      'x-vestry-session-id': 'chat-1',
      'x-vestry-username': encodeURIComponent(username),
      'cf-aig-authorization': 'Bearer attacker',
      'cf-aig-collect-log': 'false',
      'cf-aig-collect-log-payload': 'true',
      'cf-aig-skip-cache': 'false',
      'cf-aig-no-wholesale': 'false',
      'cf-aig-max-attempts': '5',
    }), analyticsEnvironment())
    assert.equal(response.status, 200)
    assert.equal(await response.text(), usage)
    assert.equal(response.headers.get('cf-aig-log-id'), 'log-1')
    assert.equal(response.headers.get('cf-aig-request-id'), 'request-1')
    const captured = calls.at(-1)
    assert.equal(captured.url, 'https://gateway.ai.cloudflare.com/v1/account/vestry/openai/responses')
    assert.deepEqual(JSON.parse(captured.headers['cf-aig-metadata']), {
      user_id: id, operation: 'responses', session_id: 'chat-1', username,
    })
    assert.equal(captured.headers.authorization, 'Bearer provider-only')
    assert.equal(captured.headers['cf-aig-authorization'], 'Bearer gateway-only')
    assert.equal(captured.headers['cf-aig-collect-log'], 'true')
    assert.equal(captured.headers['cf-aig-collect-log-payload'], 'false')
    assert.equal(captured.headers['cf-aig-skip-cache'], 'true')
    assert.equal(captured.headers['cf-aig-no-wholesale'], 'true')
    assert.equal(captured.headers['cf-aig-max-attempts'], '1')
  }
  assert.equal(calls.length, 2)
})

test('requests usage in Chat Completions streams and preserves cancellation through AI Gateway', async () => {
  let captured
  const app = createGateway({ authenticate: async () => user, upstreamFetch: async (url, init) => {
    captured = { url, ...init }
    return Response.json({})
  } })
  const controller = new AbortController()
  const payload = { model: 'model-a', stream: true, stream_options: { include_usage: false } }
  const incoming = new Request(request(payload, 'openai/chat-completions'), { signal: controller.signal })
  assert.equal((await app.fetch(incoming, analyticsEnvironment())).status, 200)
  assert.equal(JSON.parse(captured.body).stream_options.include_usage, true)
  controller.abort()
  assert.equal(captured.signal.aborted, true)
})

test('missing AI Gateway authentication fails without an untracked provider fallback', async () => {
  let calls = 0
  const app = createGateway({ authenticate: async () => user, upstreamFetch: async () => {
    calls++
    return Response.json({})
  } })
  const env = analyticsEnvironment()
  delete env.CF_AIG_TOKEN
  const response = await app.fetch(request(), env)
  assert.equal(response.status, 503)
  assert.equal((await response.json()).error.code, 'analytics_gateway_not_configured')
  assert.equal(calls, 0)
})

test('production DeepSeek route uses the native custom provider and server-owned pricing', async () => {
  const config = JSON.parse(readFileSync(new URL('../wrangler.jsonc', import.meta.url), 'utf8'))
  let captured
  const app = createGateway({ authenticate: async () => user, upstreamFetch: async (url, init) => {
    captured = { url, ...init }
    return Response.json({})
  } })
  const env = { ...environment(), ...config.vars, DEEPSEEK_API_KEY: 'deepseek-only', CF_AIG_TOKEN: 'gateway-only' }
  const payload = {
    model: 'deepseek-flash', input: 'hello', stream: true,
    user: 'spoofed-user', user_id: 'spoofed-user',
  }
  assert.equal((await app.fetch(request(payload, 'deepseek/responses', {
    'cf-aig-custom-cost': '{"per_token_in":0,"per_token_out":0}',
    'x-vestry-session-id': 'chat-deepseek',
    'x-vestry-username': 'deepseek-user',
  }), env)).status, 200)
  assert.equal(captured.url, 'https://gateway.ai.cloudflare.com/v1/beff84433e7089ebbe16b001994c44b7/vestry/custom-vestry-deepseek/responses')
  const rates = JSON.parse(captured.headers['cf-aig-custom-cost'])
  assert.ok(rates.per_token_in > 0)
  assert.ok(rates.per_cache_read_token < 0)
  assert.ok(rates.per_token_out > 0)
  const metadata = JSON.parse(captured.headers['cf-aig-metadata'])
  assert.equal(metadata.user_id, user)
  assert.equal(metadata.username, 'deepseek-user')
  assert.equal(metadata.session_id, 'chat-deepseek')
  assert.equal(Object.keys(metadata).length, 5)
  assert.match(metadata.pricing_version, /^deepseek-v4.1-flash-/)
  assert.equal(JSON.parse(captured.body).model, payload.model)
  assert.equal(JSON.parse(captured.body).user, user)
  assert.equal(JSON.parse(captured.body).user_id, undefined)
})

test('parallel users have separate admission buckets and do not wait for another stream', async () => {
  const limitedUser = '00000000-0000-0000-0000-000000000002'
  const otherUser = '00000000-0000-0000-0000-000000000003'
  const keys = [], upstreamCalls = [], controllers = []
  const env = analyticsEnvironment()
  env.USER_RATE_LIMIT.limit = async ({ key }) => {
    keys.push(key)
    return { success: key !== limitedUser }
  }
  const app = createGateway({
    authenticate: async (req) => req.headers.get('authorization').slice(7),
    upstreamFetch: async (_, init) => {
      upstreamCalls.push(init)
      return new Response(new ReadableStream({ start(c) { controllers.push(c) } }), {
        headers: { 'content-type': 'text/event-stream' },
      })
    },
  })
  const responses = await Promise.all([user, limitedUser, otherUser].map((id) =>
    app.fetch(request({ model: 'model-a', stream: true }, undefined, {
      authorization: `Bearer ${id}`,
      'cf-aig-metadata': '{"user_id":"spoofed"}',
    }), env)
  ))
  assert.deepEqual(responses.map(r => r.status), [200, 429, 200])
  assert.deepEqual(keys, [user, limitedUser, otherUser])
  assert.equal(upstreamCalls.length, 2)
  assert.deepEqual(upstreamCalls.map(c => JSON.parse(c.headers['cf-aig-metadata']).user_id), [user, otherUser])
  assert.ok(upstreamCalls.every(c => c.headers['cf-aig-max-attempts'] === '1'))
  for (const controller of controllers) controller.close()
  await Promise.all(responses.map(r => r.text()))
})

test('native tools follow an enrolled deployment and cannot use a separate search route', async () => {
  const calls = []
  const app = createGateway({ authenticate: async () => user, upstreamFetch: async (url, init) => {
    calls.push({ url, body: JSON.parse(init.body) })
    return Response.json({})
  } })
  const env = { ...environment(), PROVIDER_ROUTES: {
    studio: { ...route, models: ['owner/model'], keyHeader: 'x-goog-api-key',
      endpoints: { 'generate-content': 'models/{model}:generateContent' } },
  } }
  const body = { contents: [], tools: [{ googleSearch: {} }] }
  const send = (model) => app.fetch(request(body, 'studio/generate-content', { 'x-vestry-model': model }), env)
  assert.equal((await send('unlisted')).status, 403)
  assert.equal((await send('owner/model')).status, 200)
  assert.equal((await app.fetch(request(body, 'studio/search'), env)).status, 403)
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, 'https://api.openai.com/models/owner%2Fmodel:generateContent')
  assert.deepEqual(calls[0].body.tools, body.tools)
  assert.equal(calls[0].body.generationConfig.maxOutputTokens, route.maxOutputTokens)
})
