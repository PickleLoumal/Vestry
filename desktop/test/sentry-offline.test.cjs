const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs/promises')
const os = require('node:os')
const path = require('node:path')
const { makeOfflineTransport, serializeEnvelope, createAttachmentEnvelopeItem } = require('@sentry/core')
// The native store only needs Electron's version during module initialization.
// Its real filesystem implementation runs with an explicit temporary queue path.
Object.defineProperty(process.versions, 'electron', { value: '43.2.0', configurable: true })
const { makeElectronOfflineTransport } = require('../node_modules/@sentry/electron/main/transports/electron-offline-net.js')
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

const { desktopSentryDelivery } = require('./source-module.cjs')('sentry-delivery')
const { SentryEventPolicy } = require('./source-module.cjs')('../../packages/telemetry/sentry-event-policy')
const { createTransport } = require('@sentry/core')
const id = n => n.toString(16).padStart(32, '0')
function issue(n) {
  const env = envelope()
  env[0].event_id = id(n)
  env[1][0][1] = {
    event_id: id(n), release: 'desktop@test', message: `test issue ${n}`,
    exception: { values: [{ type: 'Error', value: `test issue ${n}` }] },
  }
  return env
}
function fixture(dir, policy, request, consent = () => true, capacity = 30, bufferSize) {
  const delivery = desktopSentryDelivery(dir, consent, policy, capacity)
  const transport = makeElectronOfflineTransport(delivery.observe(
    options => createTransport(options, request)
  ))({ flushAtStartup: false, bufferSize, createStore: () => delivery.store, shouldSend: delivery.allowed, shouldStore: delivery.allowed, recordDroppedEvent() {} })
  delivery.onResume(() => { void transport.flush() })
  return { delivery, transport: { ...transport, send: env => transport.send(structuredClone(env)) } }
}
async function eventually(assertion) {
  const deadline = Date.now() + 3000
  for (;;) {
    try { await assertion(); return }
    catch (error) { if (Date.now() >= deadline) throw error }
    await new Promise(resolve => setTimeout(resolve, 25))
  }
}
async function tempQueue(t) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'vestry-sentry-delivery-'))
  t.after(() => fs.rm(dir, { recursive: true, force: true }))
  return dir
}

test('a full disk queue and a failed write release only the never-stored sample', async t => {
  const root = await tempQueue(t)
  const policy = new SentryEventPolicy()
  const first = issue(1), second = issue(2)
  const offline = async () => { throw new Error('offline') }
  const { transport } = fixture(root, policy, offline, undefined, 1)
  assert.ok(policy.beforeSend(first[1][0][1]))
  await transport.send(first)
  assert.ok(policy.beforeSend(second[1][0][1]))
  await transport.send(second)
  assert.equal(policy.beforeSend(first[1][0][1]), null)
  assert.ok(policy.beforeSend(second[1][0][1]))
  assert.equal((await fs.readdir(root)).filter(name => name.endsWith('.envelope')).length, 1)

  const badDir = path.join(root, 'a-file')
  await fs.writeFile(badDir, '')
  const broken = fixture(badDir, policy, offline)
  await assert.rejects(broken.transport.send(second), { code: 'ENOTDIR' })
  assert.ok(policy.beforeSend(second[1][0][1]))
})

test('a new process replays an interrupted lease with original bytes and releases a rejected sample', async t => {
  const root = await tempQueue(t)
  let cache
  const storage = { read: () => cache, write: value => { cache = value } }
  const original = issue(3)
  const other = issue(4)
  const policy = new SentryEventPolicy(storage)
  const offline = fixture(root, policy, async () => { throw new Error('offline') })
  for (const env of [original, other]) {
    assert.ok(policy.beforeSend(env[1][0][1]))
    await offline.transport.send(env)
  }
  // Simulate death after an SDK retry shifted the event but before a response.
  assert.equal((await offline.delivery.store.shift())[0].event_id, id(3))
  const restarted = new SentryEventPolicy(storage)
  const requests = []
  const next = fixture(root, restarted, async ({ body }) => {
    requests.push(require('@sentry/core').parseEnvelope(body))
    return { statusCode: requests.length === 1 ? 413 : 200 }
  })
  await next.transport.flush()
  await eventually(() => assert.equal(requests.length, 2))
  assert.deepEqual(requests.map(env => env[0].event_id), [id(3), id(4)])
  assert.deepEqual(requests[0][1].map(([item]) => item.type), ['event'])
  assert.doesNotMatch(JSON.stringify(requests), /FULL_ATTACHMENT_CANARY|BODY_CANARY/)
  assert.equal(requests[0][1][0][1].exception.values[0].type, 'Error')
  assert.ok(restarted.beforeSend(original[1][0][1]))
  assert.equal(restarted.beforeSend(other[1][0][1]), null)
  await eventually(async () => assert.deepEqual(await fs.readdir(root), []))
})

test('revocation clears every queued sample, including a late failure after consent is granted again', async t => {
  const root = await tempQueue(t)
  const policy = new SentryEventPolicy()
  let consent = true
  let reject
  let delayed = false
  let sends = 0
  const native = fixture(root, policy, async () => {
    sends++
    if (!delayed) throw new Error('offline')
    return new Promise((_, fail) => { reject = fail })
  }, () => consent)
  for (const n of [5, 6]) {
    const env = issue(n)
    assert.ok(policy.beforeSend(env[1][0][1]))
    await native.transport.send(env)
  }
  delayed = true
  const pending = native.transport.send(issue(7))
  await eventually(() => assert.equal(typeof reject, 'function'))
  const queuedRead = native.delivery.store.shift()
  consent = false
  const revoking = native.delivery.revoke()
  consent = true
  assert.equal(await queuedRead, undefined)
  await revoking
  reject(new Error('late offline failure'))
  await assert.rejects(pending)
  assert.equal(await native.delivery.store.shift(), undefined)
  assert.equal(sends, 3)
  for (const n of [5, 6]) assert.ok(policy.beforeSend(issue(n)[1][0][1]))
})

test('purges legacy bodies and drops rate-limited events without replay', async t => {
  const root = await tempQueue(t)
  await createOfflineStore({ queuePath: root }).push(issue(9))
  const policy = new SentryEventPolicy()
  let sends = 0
  const native = fixture(root, policy, async () => {
    sends++
    return { statusCode: 429, headers: { 'x-sentry-rate-limits': '1:error:organization' } }
  })
  await native.transport.send(issue(8))
  await native.transport.send(issue(10))
  await native.transport.flush()
  await eventually(async () => assert.deepEqual(await fs.readdir(root), []))
  assert.equal(sends, 1)
  await new Promise(resolve => setTimeout(resolve, 1050))
  await native.transport.flush()
  assert.equal(sends, 1)
  await native.transport.send(issue(11))
  assert.equal(sends, 2)
})

test('SDK send-buffer overflow and a temporary HTTP failure retain one sample until replay succeeds', async t => {
  const root = await tempQueue(t)
  const policy = new SentryEventPolicy()
  let release
  const ids = []
  const native = fixture(root, policy, async ({ body }) => {
    ids.push(require('@sentry/core').parseEnvelope(body)[0].event_id)
    if (ids.length === 1) return new Promise(resolve => { release = () => resolve({ statusCode: 200 }) })
    return { statusCode: ids.length === 2 ? 503 : 200 }
  }, undefined, 30, 1)
  const first = issue(10), deferred = issue(11)
  assert.ok(policy.beforeSend(first[1][0][1]))
  const sending = native.transport.send(first)
  await eventually(() => assert.equal(typeof release, 'function'))
  assert.ok(policy.beforeSend(deferred[1][0][1]))
  await native.transport.send(deferred)
  assert.deepEqual(ids, [id(10)])
  assert.equal((await fs.readdir(root)).length, 1)
  release()
  await sending
  await native.transport.flush()
  await eventually(() => assert.equal(ids.length, 2))
  assert.equal((await fs.readdir(root)).length, 1)
  assert.equal(policy.beforeSend(deferred[1][0][1]), null)
  await native.transport.flush()
  await eventually(() => assert.equal(ids.length, 3))
  assert.deepEqual(ids, [id(10), id(11), id(11)])
  await eventually(async () => assert.deepEqual(await fs.readdir(root), []))
})

test('expired and corrupted queue bodies release claims while intact events still replay', async t => {
  const root = await tempQueue(t)
  const policy = new SentryEventPolicy()
  const native = fixture(root, policy, async () => { throw new Error('offline') })
  for (const n of [12, 13, 14]) {
    const env = issue(n)
    assert.ok(policy.beforeSend(env[1][0][1]))
    await native.transport.send(env)
  }
  const files = (await fs.readdir(root)).sort()
  const old = files[0].replace(/^technical-\d{13}/, 'technical-' + String(Date.now() - 31 * 86400_000))
  await fs.rename(path.join(root, files[0]), path.join(root, old))
  await fs.writeFile(path.join(root, files[1]), 'truncated envelope')
  const selected = await native.delivery.store.shift()
  assert.equal(selected[0].event_id, id(14))
  assert.ok(policy.beforeSend(issue(12)[1][0][1]))
  assert.ok(policy.beforeSend(issue(13)[1][0][1]))
  assert.equal(policy.beforeSend(issue(14)[1][0][1]), null)
})
