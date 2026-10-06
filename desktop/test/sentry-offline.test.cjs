const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs/promises')
const os = require('node:os')
const path = require('node:path')
const { makeOfflineTransport, serializeEnvelope, createAttachmentEnvelopeItem } = require('@sentry/core')
// The native store only needs Electron's version during module initialization.
// Its real filesystem implementation runs with an explicit temporary queue path.
Object.defineProperty(process.versions, 'electron', { value: '43.2.0', configurable: true })
const { createOfflineStore } = require('../node_modules/@sentry/electron/main/transports/offline-store.js')
delete process.versions.electron

const envelope = () => [
  { event_id: 'a'.repeat(32), sent_at: new Date().toISOString() },
  [
    [{ type: 'event' }, { message: 'Native transport test', contexts: { body: 'BODY_CANARY' } }],
    createAttachmentEnvelopeItem({ filename: 'vestry-diagnostics.json', data: 'FULL_ATTACHMENT_CANARY' }),
  ],
]

test('native Electron disk queue preserves the event and attachment across a store restart', async (t) => {
  const queuePath = await fs.mkdtemp(path.join(os.tmpdir(), 'vestry-sentry-native-'))
  t.after(() => fs.rm(queuePath, { recursive: true, force: true }))
  const transport = makeOfflineTransport(() => ({
    send: async () => { throw new Error('Network unavailable') },
    flush: async () => true,
  }))({ createStore: createOfflineStore, queuePath })
  const original = envelope()
  await transport.send(original)
  const restarted = createOfflineStore({ queuePath })
  const restored = await restarted.shift()
  assert.deepEqual(serializeEnvelope(restored), serializeEnvelope(original))
})

test('native queue retries the whole envelope when connectivity returns', async (t) => {
  const queuePath = await fs.mkdtemp(path.join(os.tmpdir(), 'vestry-sentry-retry-'))
  t.after(() => fs.rm(queuePath, { recursive: true, force: true }))
  const original = envelope()
  await createOfflineStore({ queuePath }).push(original)
  let delivered
  const finished = new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error('Native retry did not run')), 2000)
    delivered = (event) => { clearTimeout(timeout); resolve(event) }
  })
  const transport = makeOfflineTransport(() => ({
    send: async (event) => { delivered(event); return { statusCode: 200 } },
    flush: async () => true,
  }))({ createStore: createOfflineStore, queuePath })
  await transport.flush()
  const restored = await finished
  assert.deepEqual(serializeEnvelope([original[0], restored[1]]), serializeEnvelope(original))
  assert.equal(await createOfflineStore({ queuePath }).shift(), undefined)
})

test('revoking crash consent prevents delivery of an envelope already queued on disk', async (t) => {
  const queuePath = await fs.mkdtemp(path.join(os.tmpdir(), 'vestry-sentry-consent-'))
  t.after(() => fs.rm(queuePath, { recursive: true, force: true }))
  await createOfflineStore({ queuePath }).push(envelope())
  let sends = 0
  const transport = makeOfflineTransport(() => ({
    send: async () => { sends++; return { statusCode: 200 } },
    flush: async () => true,
  }))({ createStore: createOfflineStore, queuePath, shouldSend: () => false, shouldStore: () => false })
  await transport.flush()
  await new Promise((resolve) => setTimeout(resolve, 200))
  assert.equal(sends, 0)
  assert.equal(await createOfflineStore({ queuePath }).shift(), undefined)
})
