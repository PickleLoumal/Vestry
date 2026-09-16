const assert = require('node:assert/strict')
const test = require('node:test')

const { normalizeTelemetryPreferences } = require('../dist/desktop-preferences.js')
const { scrubSentryEvent } = require('../dist/sentry.js')

test('desktop telemetry defaults to no consent and no crash reporting', () => {
  assert.deepEqual(
    normalizeTelemetryPreferences({ productAnalytics: true, crashReports: true }),
    {
      productAnalytics: false,
      crashReports: false,
      consentGranted: false,
    }
  )
})

test('desktop telemetry preserves independently consented Sentry signals', () => {
  assert.deepEqual(
    normalizeTelemetryPreferences({
      productAnalytics: true,
      crashReports: false,
      consentGranted: true,
    }),
    {
      productAnalytics: true,
      crashReports: false,
      consentGranted: true,
    }
  )
})

test('desktop crash events exclude local paths and free-form payloads', () => {
  const scrubbed = scrubSentryEvent({
    message: 'Migration failed for /Users/alex/private-ledger',
    request: {
      url: 'http://127.0.0.1:8642/accounts/Alice-private-account?token=secret',
      data: { accountName: 'Private account' },
    },
    extra: { prompt: 'private prompt' },
    fingerprint: ['Private account'],
    threads: { values: [{ name: 'Alice private thread' }] },
    contexts: {
      os: { name: 'macOS', username: 'Alice' },
      custom: { accountName: 'Private account' },
    },
    exception: {
      values: [
        {
          type: 'Error',
          value: 'Could not open /Users/alex/private-ledger',
          stacktrace: {
            frames: [
              {
                filename: '/Users/alex/Vestry/desktop/dist/main.js',
                abs_path: '/Users/alex/Vestry/desktop/dist/main.js',
                function: 'boot',
                lineno: 42,
                vars: { token: 'secret' },
              },
            ],
          },
        },
      ],
    },
  })

  assert.equal(scrubbed.message, 'Application error')
  assert.deepEqual(scrubbed.request, {
    url: 'http://127.0.0.1:8642/accounts/{account_id}',
  })
  assert.deepEqual(scrubbed.contexts, { os: { name: 'macOS' } })
  assert.deepEqual(scrubbed.exception.values[0], {
    type: 'Error',
    value: 'Error in boot',
    stacktrace: {
      frames: [{ filename: 'app:///desktop/dist/main.js', function: 'boot', lineno: 42 }],
    },
  })
  assert.equal('extra' in scrubbed, false)
  assert.equal('fingerprint' in scrubbed, false)
  assert.equal('threads' in scrubbed, false)
  assert.equal(JSON.stringify(scrubbed).includes('/Users/alex'), false)
  assert.equal(JSON.stringify(scrubbed).includes('Private account'), false)
})

test('HTTP errors keep status through causes, with no bodies or attachments', () => {
  const privateValue = 'alice@example.com sk-secret account balance 123456'
  const cause = Object.assign(new Error(privateValue), { status: 403, body: privateValue })
  const wrapper = new Error(privateValue, { cause })
  const hint = { originalException: wrapper, attachments: [{ data: privateValue }] }
  const result = scrubSentryEvent({
    request: { url: 'https://alice:secret@example.com/transactions/suggest-defaults?token=secret', method: 'POST', data: privateValue },
    exception: { values: [
      { type: 'Error', value: privateValue, mechanism: { type: 'chained', handled: true, exception_id: 1, parent_id: 0, data: privateValue } },
      { type: 'Error', value: privateValue, mechanism: { type: 'generic', handled: false, exception_id: 0 } },
    ] },
    contexts: { trace: { trace_id: 'a'.repeat(32), span_id: 'b'.repeat(16), data: privateValue } },
    breadcrumbs: [{ category: 'fetch', data: { method: 'POST', status_code: 403, body: privateValue } }],
  }, hint)
  assert.equal(result.tags.http_status, 403)
  assert.equal(result.tags.error_code, 'permission_denied')
  assert.equal(result.exception.values[0].value, 'HTTP 403 (permission_denied)')
  assert.equal(result.exception.values[1].value, 'Caused by HTTP 403 (permission_denied)')
  assert.deepEqual(result.request, { url: 'https://example.com/transactions/suggest-defaults', method: 'POST' })
  assert.equal(result.exception.values[0].mechanism.parent_id, 0)
  assert.equal(result.exception.values[1].mechanism.handled, false)
  assert.equal(result.contexts.trace.trace_id, 'a'.repeat(32))
  assert.deepEqual(result.breadcrumbs[0].data, { method: 'POST', status_code: 403 })
  assert.deepEqual(hint.attachments, [])
  assert.ok(!JSON.stringify(result).includes(privateValue))
})

test('system failures and JavaScript runtime failures have useful fixed diagnoses', () => {
  for (const [error, code, expected] of [
    [Object.assign(new Error('private file'), { code: 'ENOSPC', path: '/Users/alice/private.csv' }), 'ENOSPC', 'System error (ENOSPC)'],
    [new TypeError("Cannot read properties of undefined (reading 'private account')"), 'null_property_access', 'Cannot access a property of null or undefined'],
    [new TypeError('Failed to fetch'), 'network_error', 'Network transport failed'],
  ]) {
    const result = scrubSentryEvent({ exception: { values: [{ type: error.name, value: error.message }] } }, { originalException: error })
    assert.equal(result.tags.error_code, code)
    assert.equal(result.exception.values[0].value, expected)
    assert.ok(!JSON.stringify(result).includes('private'))
  }
})

test('source map URLs and static desktop exit messages survive', () => {
  const result = scrubSentryEvent({
    message: 'Renderer process exited', tags: { reason: 'crashed', exit_code: 9 },
    exception: { values: [{ type: 'TypeError', value: 'private', stacktrace: { frames: [{ filename: 'https://app.example.com/assets/index-B123.js?secret=private', lineno: 4, colno: 20 }] } }] },
  })
  assert.equal(result.message, 'Renderer process exited')
  assert.equal(result.tags.exit_code, 9)
  assert.equal(result.exception.values[0].stacktrace.frames[0].filename, 'https://app.example.com/assets/index-B123.js')
})

test('diagnostics ignore invalid status/code values and stop cyclic causes', () => {
  const error = Object.assign(new Error('private'), { status: '403 private', code: 'sk-private' })
  error.cause = error
  const result = scrubSentryEvent({ exception: { values: [{ type: 'Error', value: error.message }] } }, { originalException: error })
  assert.equal(result.tags.http_status, undefined)
  assert.equal(result.tags.error_code, undefined)
  assert.ok(!JSON.stringify(result).includes('private'))
})

test('thread stacks and debug IDs remain usable without machine paths', () => {
  const filename = '/Users/alice/Vestry/desktop/dist/main.js?token=private'
  const result = scrubSentryEvent({
    threads: { values: [{ id: 1, name: 'private account', crashed: true, stacktrace: { frames: [{ filename, function: 'boot', vars: { body: 'private account' } }] } }] },
    debug_meta: { images: [{ type: 'sourcemap', code_file: filename, debug_id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee', extra: 'private account' }] },
  })
  assert.equal(result.threads.values[0].stacktrace.frames[0].filename, 'app:///desktop/dist/main.js')
  assert.equal(result.debug_meta.images[0].code_file, result.threads.values[0].stacktrace.frames[0].filename)
  assert.equal(result.debug_meta.images[0].debug_id, 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')
  assert.ok(!JSON.stringify(result).includes('private'))
  assert.ok(!JSON.stringify(result).includes('/Users/alice'))
})
