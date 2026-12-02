const assert = require('node:assert/strict')
const test = require('node:test')

const { buildDesktopCsp } = require('../dist/csp.js')
const {
  desktopStartupCookieOrigins,
  encodeCorsAllowedOrigins,
  isLoopbackHttpUrl,
  isSafeExternalUrl,
  isTrustedRendererUrl,
} = require('../dist/security.js')

test('startup authorization follows the Vite proxy origin in development', () => {
  assert.deepEqual(
    desktopStartupCookieOrigins(8642, 'http://localhost:5173/overview'),
    ['http://127.0.0.1:8642', 'http://localhost:5173']
  )
  assert.deepEqual(desktopStartupCookieOrigins(49152, null), [
    'http://127.0.0.1:49152',
  ])
  assert.deepEqual(
    desktopStartupCookieOrigins(49152, 'https://example.com/overview'),
    ['http://127.0.0.1:49152']
  )
})

test('CORS origins cross the process boundary as one JSON list contract', () => {
  const encoded = encodeCorsAllowedOrigins([
    'http://localhost:5173/overview',
    'http://localhost:5173',
    'http://127.0.0.1:49152',
    'https://example.com',
  ])

  assert.deepEqual(JSON.parse(encoded), [
    'http://localhost:5173',
    'http://127.0.0.1:49152',
  ])
  assert.equal(encodeCorsAllowedOrigins([]), undefined)
})

test('renderer trust is exact-origin, not all localhost ports', () => {
  const trusted = new Set(['http://127.0.0.1:49152'])

  assert.equal(
    isTrustedRendererUrl('http://127.0.0.1:49152/overview', trusted),
    true
  )
  assert.equal(
    isTrustedRendererUrl('http://127.0.0.1:5173/overview', trusted),
    false
  )
  assert.equal(
    isTrustedRendererUrl('http://localhost:49152/overview', trusted),
    false
  )
  assert.equal(
    isTrustedRendererUrl('data:text/html,<script>alert(1)</script>', trusted),
    false
  )
})

test('development renderer URLs must use an explicit loopback HTTP origin', () => {
  assert.equal(isLoopbackHttpUrl('http://localhost:5173/overview'), true)
  assert.equal(isLoopbackHttpUrl('http://127.0.0.1:5173/overview'), true)
  assert.equal(isLoopbackHttpUrl('https://example.com/overview'), false)
  assert.equal(isLoopbackHttpUrl('http://localhost.evil.example/overview'), false)
})

test('external navigation only opens credential-free HTTPS URLs', () => {
  assert.equal(isSafeExternalUrl('https://example.com/help'), true)
  assert.equal(isSafeExternalUrl('http://example.com/help'), false)
  assert.equal(isSafeExternalUrl('file:///etc/passwd'), false)
  assert.equal(isSafeExternalUrl('https://user:password@example.com/'), false)
})

test('production CSP contains exact loopback origins and allows only same-origin frames', () => {
  const csp = buildDesktopCsp(
    {},
    { localConnectOrigins: ['http://127.0.0.1:49152'] }
  )

  assert.match(csp, /http:\/\/127\.0\.0\.1:49152/)
  assert.match(csp, /ws:\/\/127\.0\.0\.1:49152/)
  assert.doesNotMatch(csp, /localhost:\*/)
  assert.doesNotMatch(csp, /127\.0\.0\.1:\*/)
  assert.match(csp, /frame-src 'self'/)
  assert.match(csp, /frame-ancestors 'none'/)
})

test('embedded renderer CSP allows only a same-origin parent and blocks nested frames', () => {
  const csp = buildDesktopCsp({}, { documentType: 'same-origin-frame' })

  assert.match(csp, /frame-src 'none'/)
  assert.match(csp, /frame-ancestors 'self'/)
})
