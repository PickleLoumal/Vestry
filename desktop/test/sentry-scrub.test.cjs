const assert = require('node:assert/strict')
const test = require('node:test')

const {
  normalizeTelemetryPreferences,
  scrubSentryEvent,
} = require('../dist/sentry-scrub.js')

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
    url: 'http://127.0.0.1:8642/accounts/:id',
  })
  assert.deepEqual(scrubbed.contexts, { os: { name: 'macOS' } })
  assert.deepEqual(scrubbed.exception.values[0], {
    type: 'Error',
    value: 'Application error',
    stacktrace: {
      frames: [{ filename: 'app:///main.js', function: 'boot', lineno: 42 }],
    },
  })
  assert.equal('extra' in scrubbed, false)
  assert.equal('fingerprint' in scrubbed, false)
  assert.equal('threads' in scrubbed, false)
  assert.equal(JSON.stringify(scrubbed).includes('/Users/alex'), false)
  assert.equal(JSON.stringify(scrubbed).includes('Private account'), false)
})
