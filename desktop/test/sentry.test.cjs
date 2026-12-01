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

test('Electron SDK filtering keeps native updater and startup exceptions and rejects Chromium noise', async () => {
  const { NodeClient, Scope, defaultStackParser, eventFiltersIntegration, inboundFiltersIntegration } = require('@sentry/node')
  const { desktopSentryIntegrations } = require('./source-module.cjs')('sentry-integrations')
  const filter = eventFiltersIntegration()
  const disabled = ['ChildProcess', 'Dedupe', 'ElectronMinidump', 'SentryMinidump', 'LocalVariables',
    'Screenshots', 'MainProcessSession', 'PreloadInjection', 'RendererEventLoopBlock']
  assert.deepEqual(desktopSentryIntegrations([filter, ...disabled.map(name => ({ name }))]), [filter])
  assert.equal(desktopSentryIntegrations([inboundFiltersIntegration()]).length, 1)
  const events = []
  const client = new NodeClient({
    dsn: 'https://public@example.invalid/1',
    stackParser: defaultStackParser,
    integrations: desktopSentryIntegrations([filter]),
    sendClientReports: false,
    transport: () => ({
      send: async ([, items]) => {
        for (const [header, payload] of items) if (header.type === 'event') events.push(payload)
        return { statusCode: 200 }
      },
      flush: async () => true,
    }),
  })
  client.init()
  const scope = new Scope()
  scope.setClient(client)
  scope.captureException(new Error('Script error.'))
  scope.captureException(new Error('ResizeObserver loop completed with undelivered notifications.'))
  for (const [stage, message] of [
    ['desktop_update', 'Sparkle update failed (SUSparkleErrorDomain:3001)'],
    ['desktop_update_setup', 'Could not load the native Sparkle binding'],
  ]) {
    scope.setTag('stage', stage)
    scope.captureException(new Error(message))
  }
  await client.close()
  assert.deepEqual(events.map(event => event.tags.stage).sort(), ['desktop_update', 'desktop_update_setup'])
  assert.ok(events.every(event => event.exception.values[0].stacktrace.frames.length > 0))
})

test('technical error events preserve stack coordinates and suppress raw diagnostic content', () => {
  const hint = { originalException: Object.assign(new Error('PRIVATE INPUT'), { status: 503 }),
    attachments: [{ filename: 'private.csv' }] }
  const result = enrichSentryEvent({ ...fixture.event, exception: { values: [{ type: 'TypeError',
    value: 'PRIVATE INPUT', stacktrace: { frames: [{ filename: '/app/main.js?secret=PRIVATE', lineno: 5,
      context_line: 'PRIVATE source', vars: { body: 'PRIVATE' } }] } }] } }, hint)
  assert.deepEqual(hint.attachments, [])
  assert.equal(result.tags.http_status, 503)
  assert.deepEqual(result.exception.values[0].stacktrace.frames, [{ filename: '/app/main.js', lineno: 5 }])
  assert.doesNotMatch(JSON.stringify(result), /PRIVATE|BULK_CONTENT_CANARY|COOKIE_CREDENTIAL/)
})

test('source maps retain bundle locations without home directories or document URLs', () => {
  const filename = 'file:///Users/PRIVATE/Vestry.app/Contents/Resources/app.asar/dist/main.js'
  const event = enrichSentryEvent({
    contexts: { operation: { api_route: '/market/quote/PRIVATE' } },
    debug_meta: { images: [{ type: 'sourcemap', debug_id: 'map-id', code_file: filename }] },
    exception: { values: [{ type: 'Error', stacktrace: { frames: [
      { filename, lineno: 18 }, { filename: 'blob:https://example.com/PRIVATE' },
      { filename: 'https://user:PRIVATE@example.com/assets/renderer.js?token=PRIVATE' },
    ] } }] },
  })
  assert.equal(event.debug_meta.images[0].code_file, 'app:///dist/main.js')
  assert.deepEqual(event.exception.values[0].stacktrace.frames, [
    { filename: 'app:///dist/main.js', lineno: 18 }, {}, { filename: 'https://example.com/assets/renderer.js' },
  ])
  assert.doesNotMatch(JSON.stringify(event), /PRIVATE/)
})
