const assert = require('node:assert/strict')
const test = require('node:test')
const { readFileSync } = require('node:fs')
const { transformSync } = require('../../frontend/node_modules/esbuild')
// Run the actual shared source without depending on a stale desktop build.
const source = readFileSync(require('node:path').join(__dirname, '../../packages/telemetry/sentry.ts'), 'utf8')
const compiled = { exports: {} }
new Function('module', 'exports', transformSync(source, { loader: 'ts', format: 'cjs' }).code)(compiled, compiled.exports)
const { enrichSentryEvent } = compiled.exports
const fixture = require('../../benchmarks/sentry_diagnostics/detail_fixture.json')

test('detailed diagnostics survive while structured credentials are filtered', () => {
  const result = enrichSentryEvent(structuredClone(fixture.event))
  const serialized = JSON.stringify(result)
  for (const value of Object.values(fixture.diagnostics)) assert.ok(serialized.includes(value), value)
  for (const value of ['COOKIE_CREDENTIAL', 'PASSWORD_CREDENTIAL', 'NESTED_CREDENTIAL']) assert.ok(!serialized.includes(value), value)
  assert.equal(result.request.headers.Cookie, '[Filtered]')
  assert.ok(serialized.includes('BULK_CONTENT_CANARY'))
})

test('cause chains retain original descriptions and API error details', () => {
  const cause = Object.assign(new Error('Model quota exhausted'), { status: 429, body: { error: { code: 'quota_exceeded', api_key: 'SECRET' } } })
  const wrapper = new Error('Proposal failed', { cause })
  const hint = { originalException: wrapper, attachments: [{ filename: 'private.csv' }] }
  const result = enrichSentryEvent({ exception: { values: [{ type: 'Error', value: cause.message }, { type: 'Error', value: wrapper.message }] } }, hint)
  assert.equal(result.tags.http_status, 429)
  assert.deepEqual(result.exception.values.map(e => e.value), ['Model quota exhausted', 'Proposal failed'])
  assert.equal(result.contexts.exception_details.exceptions[0].api_error.error.code, 'quota_exceeded')
  assert.equal(result.contexts.exception_details.exceptions[0].api_error.error.api_key, '[Filtered]')
  assert.ok(!JSON.stringify(result).includes('SECRET'))
  assert.deepEqual(hint.attachments, [{ filename: 'private.csv' }])
})

test('SDK source map coordinates, source lines, and grouping are not rewritten', () => {
  const event = { debug_meta: { images: [{ type: 'sourcemap', code_file: '/app/dist/main.js', debug_id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee' }] }, fingerprint: ['{{ default }}', 'domain-failure'], exception: { values: [{ value: 'Cannot access field liquidity_flag', stacktrace: { frames: [{ filename: '/app/dist/main.js', abs_path: '/app/dist/main.js', context_line: 'read(row.liquidity_flag)', lineno: 10, colno: 3 }] } }] } }
  assert.deepEqual(enrichSentryEvent(structuredClone(event)).exception, event.exception)
  assert.deepEqual(enrichSentryEvent(structuredClone(event)).debug_meta, event.debug_meta)
  assert.deepEqual(enrichSentryEvent(structuredClone(event)).fingerprint, event.fingerprint)
})

test('nested original text and circular error chains remain diagnosable', () => {
  const error = Object.assign(new Error('Authorization: Bearer TOKEN_SECRET; api_key="KEY WITH SPACES"; https://alice:DB_SECRET@example.com/db'), { status: 503 })
  error.cause = error
  const result = enrichSentryEvent({ exception: { values: [{ type: 'Error', value: error.message }] }, extra: { settings: { access_token: 'ACCESS_SECRET' } } }, { originalException: error })
  for (const text of ['TOKEN_SECRET', 'KEY WITH SPACES', 'DB_SECRET']) assert.ok(JSON.stringify(result).includes(text), text)
  assert.equal(result.extra.settings.access_token, '[Filtered]')
  assert.ok(!JSON.stringify(result).includes('ACCESS_SECRET'))
})

test('serialized structured log messages retain original content', () => {
  const value = "{'headers': {'Cookie': 'sid=COOKIE_ONE; csrf=COOKIE_TWO', 'x-api-key': 'API_CREDENTIAL'}, 'client_secret': 'CLIENT_CREDENTIAL'}"
  const result = enrichSentryEvent({ logentry: { message: value } })
  for (const secret of ['COOKIE_ONE', 'COOKIE_TWO', 'API_CREDENTIAL', 'CLIENT_CREDENTIAL']) assert.ok(JSON.stringify(result).includes(secret), secret)
})
