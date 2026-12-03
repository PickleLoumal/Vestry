import { createRemoteJWKSet, jwtVerify, customFetch } from 'jose'
import { Hono } from 'hono'
import { bodyLimit } from 'hono/body-limit'
import { deepSeekGatewayCost } from './deepseek-cost.js'
import { bridgeResponsesWebSocket } from './responses-websocket.js'

const MAX_BODY = 8 * 1024 * 1024
const OPERATIONS = new Set([
  'responses',
  'chat-completions',
  'systemone',
  'generate-content',
  'stream-generate-content',
])
const isGeminiOperation = (operation) => operation === 'generate-content' || operation === 'stream-generate-content'
const error = (status, code, headers) =>
  Response.json({ error: { message: code, type: 'vestry_gateway', code } }, { status, headers })

export function createAuthenticator(fetchJwks = fetch) {
  const jwks = new Map()
  return async function verifyUser(request, env) {
    const bearer = request.headers.get('authorization')
    if (!bearer?.startsWith('Bearer ')) return null
    const issuer = `${env.SUPABASE_URL.replace(/\/$/, '')}/auth/v1`
    let keys = jwks.get(issuer)
    if (!keys) {
      keys = createRemoteJWKSet(new URL(`${issuer}/.well-known/jwks.json`), {
        [customFetch]: fetchJwks,
      })
      jwks.set(issuer, keys)
    }
    let payload
    try {
      const verified = await jwtVerify(bearer.slice(7), keys, {
        issuer,
        audience: env.SUPABASE_AUDIENCE || 'authenticated',
        algorithms: ['ES256', 'RS256'],
        requiredClaims: ['sub', 'exp', 'iat'],
      })
      payload = verified.payload
    } catch (err) {
      // Invalid credentials are 401; JWKS/network/configuration failures are
      // service failures, and must not tell clients to discard a valid login.
      if ([
        'ERR_JWT_EXPIRED', 'ERR_JWT_CLAIM_VALIDATION_FAILED', 'ERR_JWT_INVALID',
        'ERR_JWS_INVALID', 'ERR_JWS_SIGNATURE_VERIFICATION_FAILED',
        'ERR_JOSE_ALG_NOT_ALLOWED', 'ERR_JWKS_NO_MATCHING_KEY',
      ].includes(err?.code)) return null
      throw err
    }
    if (
      payload.role !== 'authenticated' ||
      payload.is_anonymous === true ||
      !/^[0-9a-f-]{36}$/i.test(payload.sub)
    )
      return null
    return payload.sub
  }
}

function routesFor(env) {
  const routes =
    typeof env.PROVIDER_ROUTES === 'string'
      ? JSON.parse(env.PROVIDER_ROUTES)
      : env.PROVIDER_ROUTES || {}
  for (const [provider, route] of Object.entries(routes)) {
    const origin = new URL(route.baseUrl)
    if (
      origin.protocol !== 'https:' ||
      origin.username ||
      origin.password ||
      origin.search ||
      origin.hash
    )
      throw new Error('invalid upstream')
    if (
      !/^[a-z][a-z0-9_-]*$/.test(provider) ||
      !Array.isArray(route.models) ||
      !route.models.every((m) => typeof m === 'string' && /^[a-zA-Z0-9_-][a-zA-Z0-9._-]*(?:\/[a-zA-Z0-9_-][a-zA-Z0-9._-]*)*$/.test(m)) ||
      !['authorization', 'x-api-key', 'x-goog-api-key'].includes(route.keyHeader) ||
      !Number.isSafeInteger(route.maxOutputTokens) ||
      route.maxOutputTokens <= 0
    )
      throw new Error('invalid routes')
    for (const [operation, path] of Object.entries(route.endpoints || {})) {
      if (
        !OPERATIONS.has(operation) ||
        typeof path !== 'string' ||
        !/^[a-zA-Z0-9_./:{}?=&-]+$/.test(path) ||
        path.startsWith('/') ||
        path.includes('..') ||
        path.includes('://') ||
        path.includes('#')
      )
        throw new Error('invalid route')
    }
  }
  return routes
}

export function prepareInferenceBody(body, { route, provider, operation, userId, allowPreviousResponse = false, model = body?.model }) {
  if (!body || typeof body !== 'object' || Array.isArray(body))
    return error(400, 'invalid_request_body')
  if (!route.models.includes(model)) return error(403, 'model_not_enabled')
  // HTTP requests are stateless; WebSocket IDs belong only to their active
  // authenticated connection. Neither transport enables stored conversations.
  if ((!allowPreviousResponse && body.previous_response_id) || body.conversation || body.background === true)
    return error(400, 'local_history_required')
  if (operation === 'responses') body.store = false
  // DeepSeek's native Responses field is `user` (Chat Completions uses
  // `user_id`). This enables provider-side cache/scheduling isolation.
  if (provider === 'deepseek' && operation === 'responses') {
    body.user = userId
    delete body.user_id
  }
  if (isGeminiOperation(operation)) {
    const config = body.generationConfig ?? {}
    if (typeof config !== 'object' || Array.isArray(config)) return error(400, 'invalid_request_body')
    const limit = config.maxOutputTokens ?? route.maxOutputTokens
    if (!Number.isSafeInteger(limit) || limit < 1 || limit > route.maxOutputTokens)
      return error(400, 'output_limit_exceeded')
    body.generationConfig = { ...config, maxOutputTokens: limit }
  } else if (operation !== 'systemone') {
    const field = operation === 'responses'
        ? 'max_output_tokens'
        : 'max_completion_tokens' in body
          ? 'max_completion_tokens'
          : 'max_tokens'
    const value = body[field] ?? route.maxOutputTokens
    if (!Number.isSafeInteger(value) || value < 1 || value > route.maxOutputTokens)
      return error(400, 'output_limit_exceeded')
    body[field] = value
    if (
      body.max_tokens > route.maxOutputTokens ||
      body.max_completion_tokens > route.maxOutputTokens
    )
      return error(400, 'output_limit_exceeded')
  }
  return null
}

function inferenceHeaders({ request, env, route, url, userId, provider, operation, body }) {
  const model = body.model
  const headers = {
    'content-type': 'application/json',
    [route.keyHeader]: `${route.keyHeader === 'authorization' ? 'Bearer ' : ''}${env[route.keySecret]}`,
  }
  if (url.origin === 'https://gateway.ai.cloudflare.com') {
    if (!env.CF_AIG_TOKEN) return error(503, 'analytics_gateway_not_configured')
    // Identity comes only from the verified Supabase JWT. Never forward
    // client gateway headers: they could change attribution or log payloads.
    headers['cf-aig-authorization'] = `Bearer ${env.CF_AIG_TOKEN}`
    // Provider is already a native Gateway dimension; leave a metadata slot
    // for the product username so DeepSeek still fits the five-entry limit.
    const metadata = { user_id: userId, operation }
    // This labels a conversation; it never supplies the authenticated identity.
    // Older installed clients without the header can still make requests.
    const sessionId = request.headers.get('x-vestry-session-id')?.trim()
    if (sessionId) metadata.session_id = sessionId
    const encodedUsername = request.headers.get('x-vestry-username')
    if (encodedUsername) {
      try {
        metadata.username = decodeURIComponent(encodedUsername)
      } catch {
        return error(400, 'invalid_username_encoding')
      }
    }
    headers['cf-aig-collect-log'] = 'true'
    headers['cf-aig-collect-log-payload'] = 'false'
    headers['cf-aig-skip-cache'] = 'true'
    headers['cf-aig-no-wholesale'] = 'true'
    // The local provider adapter already owns retries.
    headers['cf-aig-max-attempts'] = '1'
    if (provider === 'deepseek') {
      const pricing = deepSeekGatewayCost(model)
      if (!pricing) return error(503, 'model_pricing_unavailable')
      headers['cf-aig-custom-cost'] = JSON.stringify(pricing.rates)
      metadata.pricing_version = pricing.version
    }
    headers['cf-aig-metadata'] = JSON.stringify(metadata)
    if (operation === 'chat-completions' && body.stream === true) {
      body.stream_options = { ...body.stream_options, include_usage: true }
    }
  }
  return headers
}


// Dependencies are explicit so tests exercise the real policy and streaming
// boundary without contacting a model or using production credentials.
export function createGateway({
  authenticate = createAuthenticator(),
  upstreamFetch = fetch,
  webSocketPair = () => new WebSocketPair(),
  upgradeResponse = (socket) => new Response(null, { status: 101, webSocket: socket }),
} = {}) {
  const app = new Hono()
  app.onError(() => error(503, 'service_unavailable'))
  app.notFound(() => error(404, 'unknown_route'))
  app.use('/v1/*', async (c, next) => {
    const request = c.req.raw,
      env = c.env
    const userId = await authenticate(request, env)
    if (!userId) return error(401, 'sign_in_required')
    if (
      env.ALLOWED_USER_IDS &&
      !env.ALLOWED_USER_IDS.split(',')
        .map((x) => x.trim())
        .includes(userId)
    ) {
      return error(403, 'account_not_enabled')
    }
    let routes
    try {
      routes = routesFor(env)
    } catch {
      return error(503, 'service_configuration_invalid')
    }
    c.set('userId', userId)
    c.set('routes', routes)
    await next()
  })
  app.get('/v1/models', (c) => {
    const routes = c.get('routes'),
      env = c.env
    const models = Object.fromEntries(
      Object.entries(routes)
        .filter(([, route]) => env[route.keySecret])
        .map(([provider, route]) => [provider, route.models])
    )
    return Response.json({ models }, { headers: { 'cache-control': 'no-store' } })
  })
  app.use(
    '/v1/inference/*',
    bodyLimit({ maxSize: MAX_BODY, onError: () => error(413, 'request_too_large') })
  )
  app.all('/v1/inference/:provider/:operation', async (c) => {
    const request = c.req.raw,
      env = c.env,
      routes = c.get('routes'),
      userId = c.get('userId')
    const { provider, operation } = c.req.param()
    const route = Object.hasOwn(routes, provider) && routes[provider]
    if (!route || !env[route.keySecret]) return error(503, 'model_service_unavailable')
    if (operation === 'health' && ['GET', 'HEAD'].includes(request.method))
      return new Response(null, { status: 204 })
    if (request.method === 'GET' && request.headers.get('upgrade')?.toLowerCase() === 'websocket') {
      if (provider !== 'openai' || operation !== 'responses') return error(403, 'operation_not_enabled')
      const endpoint = route.endpoints?.responses
      if (!endpoint) return error(403, 'operation_not_enabled')
      if (!env.USER_RATE_LIMIT) return error(503, 'rate_limit_not_configured')
      const url = new URL(endpoint, route.baseUrl)
      const headers = inferenceHeaders({ request, env, route, url, userId, provider, operation, body: {} })
      if (headers instanceof Response) return headers
      return bridgeResponsesWebSocket({
        request, url, headers, route, userId, env, upstreamFetch,
        webSocketPair, upgradeResponse, prepareInferenceBody,
      })
    }
    if (request.method !== 'POST') return error(405, 'method_not_allowed')
    const endpoint = OPERATIONS.has(operation) && route.endpoints?.[operation]
    if (!endpoint) return error(403, 'operation_not_enabled')
    if (!env.USER_RATE_LIMIT) return error(503, 'rate_limit_not_configured')
    const { success } = await env.USER_RATE_LIMIT.limit({ key: userId })
    // The binding has a 60-second window; it does not expose the reset time.
    if (!success) return error(429, 'request_limit_reached', { 'retry-after': '60' })
    let body
    try {
      body = await c.req.json()
    } catch {
      return error(400, 'invalid_request_body')
    }
    const model = isGeminiOperation(operation) ? request.headers.get('x-vestry-model') : body?.model
    const invalidBody = prepareInferenceBody(body, { route, provider, operation, userId, model })
    if (invalidBody) return invalidBody
    const url = new URL(
      endpoint.replace('{model}', encodeURIComponent(model || '')),
      route.baseUrl
    )
    const headers = inferenceHeaders({ request, env, route, url, userId, provider, operation, body })
    if (headers instanceof Response) return headers
    let upstream
    try {
      upstream = await upstreamFetch(url.toString(), {
        method: 'POST',
        headers,
        body: JSON.stringify(body),
        redirect: 'manual',
        signal: request.signal,
      })
    } catch {
      return error(502, 'model_connection_failed')
    }
    if (upstream.status >= 300 && upstream.status < 400) {
      await upstream.body?.cancel()
      return error(502, 'upstream_redirect_rejected')
    }
    if (!upstream.ok) {
      // Log only known error categories and request correlation, never provider
      // messages, request bodies, tokens or arbitrary upstream response fields.
      const detail = await upstream.clone().json().catch(() => null)
      const code = detail?.error?.code
      console.warn({
        event: 'inference_upstream_error',
        provider,
        status: upstream.status,
        code: ['unsupported_country_region_territory', 'permission_denied',
          'invalid_api_key', 'model_not_found', 'insufficient_quota'].includes(code)
          ? code : 'unclassified_provider_error',
        requestId: upstream.headers.get('x-request-id'),
      })
    }
    const responseHeaders = new Headers({ 'cache-control': 'no-store' })
    for (const name of [
      'content-type', 'retry-after', 'x-request-id', 'request-id',
      'cf-aig-log-id', 'cf-aig-request-id',
      'x-ds-request-id',
      'x-ratelimit-limit-requests', 'x-ratelimit-remaining-requests',
      'x-ratelimit-reset-requests', 'x-ratelimit-limit-tokens',
      'x-ratelimit-remaining-tokens', 'x-ratelimit-reset-tokens',
      'x-ratelimit-limit-project-tokens', 'x-ratelimit-remaining-project-tokens',
      'x-ratelimit-reset-project-tokens',
    ]) {
      if (upstream.headers.has(name)) responseHeaders.set(name, upstream.headers.get(name))
    }
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders })
  })
  return app
}

export default createGateway()
