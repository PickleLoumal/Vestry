import { test } from 'node:test'
import assert from 'node:assert/strict'
import { generateKeyPair, exportJWK, SignJWT } from 'jose'
import { createAuthenticator, createGateway } from '../src/index.js'

test('actual JWT verification gates WS upgrades and strips client credentials before upstream', async () => {
  const user = '00000000-0000-0000-0000-000000000001'
  const { publicKey, privateKey } = await generateKeyPair('ES256')
  const jwk = { ...(await exportJWK(publicKey)), kid: 'ws-test', alg: 'ES256' }
  const calls = []
  const app = createGateway({
    authenticate: createAuthenticator(async () => Response.json({ keys: [jwk] })),
    upstreamFetch: async (url, options) => {
      calls.push({ url, options })
      return new Response(null, { status: 426 })
    },
  })
  const env = {
    SUPABASE_URL: 'https://auth.example',
    OPENAI_KEY: 'upstream-provider-key',
    PROVIDER_ROUTES: { openai: {
      baseUrl: 'https://api.openai.com/v1/', endpoints: { responses: 'responses' },
      models: ['model-a'], keyHeader: 'authorization', keySecret: 'OPENAI_KEY', maxOutputTokens: 100,
    } },
    USER_RATE_LIMIT: { limit: async () => ({ success: true }) },
  }
  const token = (expiry, role = 'authenticated') => new SignJWT({ role })
    .setProtectedHeader({ alg: 'ES256', kid: 'ws-test' })
    .setSubject(user).setAudience('authenticated').setIssuer('https://auth.example/auth/v1')
    .setIssuedAt().setExpirationTime(expiry).sign(privateKey)
  const valid = await token('1h')
  for (const bearer of [await token('-1h'), await token('1h', 'anon'), 'invalid', valid]) {
    const response = await app.fetch(new Request('https://inference.example/v1/inference/openai/responses', {
      headers: { upgrade: 'websocket', authorization: `Bearer ${bearer}`,
        cookie: 'oauth=synthetic-secret', 'x-api-key': 'client-provider-secret',
        'cf-aig-authorization': 'client-gateway-secret', 'openai-organization': 'client-org',
      },
    }), env)
    assert.equal(response.status, bearer === valid ? 426 : 401)
  }
  assert.equal(calls.length, 1)
  const { url, options } = calls[0]
  assert.equal(url, 'https://api.openai.com/v1/responses')
  assert.equal(options.method, 'GET')
  assert.equal(options.redirect, 'manual')
  assert.equal(options.headers.authorization, 'Bearer upstream-provider-key')
  for (const secret of [valid, 'synthetic-secret', 'client-provider-secret', 'client-gateway-secret', 'client-org']) {
    assert.equal(JSON.stringify(options.headers).includes(secret), false)
  }
  assert.equal(options.headers.cookie, undefined)
})
