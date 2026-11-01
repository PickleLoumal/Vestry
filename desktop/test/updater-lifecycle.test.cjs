const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { setupAutoUpdater } = require('./source-module.cjs')('updater')

function fixture(t, overrides = {}) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sparkle-'))
  const states = [], preferences = [], errors = [], calls = []
  let send, saved = { autoCheck: true, autoDownload: false, channel: 'beta' }
  const native = {
    start(options, callback) { calls.push(['start', JSON.parse(options)]); send = event => callback(JSON.stringify(event)); return JSON.stringify(saved) },
    getPreferences() { return JSON.stringify(saved) },
    setPreferences(raw) { saved = JSON.parse(raw); calls.push(['preferences', saved]) },
    checkForUpdates() { calls.push(['check']) },
    install() { calls.push(['install']) },
    dispose() { calls.push(['dispose']) },
    ...overrides,
  }
  const logFile = path.join(directory, 'updates.log')
  const controller = setupAutoUpdater({ native, preferences: { autoCheck: true, autoDownload: true, channel: 'beta' }, logFile,
    onStatusChange: state => states.push(state), onPreferencesChange: value => preferences.push(value), onFailure: error => errors.push(error) })
  t.after(() => { controller.dispose(); fs.rmSync(directory, { recursive: true, force: true }) })
  return { controller, calls, states, preferences, errors, logFile, send: event => send(event) }
}

test('Sparkle owns checks, standard install UI, and persisted native preferences', async t => {
  const f = fixture(t)
  // Native preference is authoritative after the one-time migration, even when
  // the legacy JSON mirror disagrees with the native update-window checkbox.
  assert.equal(f.controller.getPreferences().autoDownload, false)
  assert.equal(f.preferences.at(-1).autoDownload, false)
  f.controller.checkForUpdates()
  await f.controller.install()
  assert.deepEqual(f.calls.slice(-2), [['check'], ['install']])
  f.controller.setPreferences({ autoCheck: false, autoDownload: true, channel: 'stable' })
  assert.deepEqual(f.preferences.at(-1), { autoCheck: false, autoDownload: true, channel: 'stable' })
})

test('native update phases and installation receipts cross the Electron boundary', t => {
  const f = fixture(t)
  for (const phase of ['checking', 'available', 'downloading', 'staging', 'ready']) {
    f.send({ event: 'state', state: { phase, version: '1.1.0' } })
  }
  assert.deepEqual(f.states.map(s => s.phase), ['checking', 'available', 'downloading', 'staging', 'ready'])
  assert.equal(f.states[2].percent, 0)
  f.send({ event: 'prepared', version: '1.1.0' })
  assert.equal(JSON.parse(fs.readFileSync(f.logFile + '.pending', 'utf8')).version, '1.1.0')
  f.send({ event: 'error', message: 'The update signature is invalid' })
  assert.equal(f.states.at(-1).phase, 'failed')
  assert.match(f.errors[0].message, /signature/)
})

test('native checkbox changes are reflected in Settings and malformed events are reported', t => {
  const f = fixture(t)
  const next = { autoCheck: false, autoDownload: false, channel: 'beta' }
  f.send({ event: 'preferences', preferences: next })
  assert.deepEqual(f.preferences.at(-1), next)
  f.send({ event: 'preferences', preferences: { autoDownload: 'false' } })
  assert.equal(f.errors.length, 1)
})

test('rejecting a channel switch leaves the previous persisted preferences intact', t => {
  const f = fixture(t, { setPreferences() { throw new Error('Finish the current update') } })
  assert.throws(() => f.controller.setPreferences({ autoCheck: true, autoDownload: true, channel: 'stable' }), /Finish/)
  assert.equal(f.preferences.length, 1)
  assert.equal(f.controller.getPreferences().channel, 'beta')
})

test('disposal is idempotent and suppresses late native notifications', t => {
  const f = fixture(t)
  f.controller.dispose(); f.controller.dispose()
  f.send({ event: 'state', state: { phase: 'checking' } })
  f.controller.checkForUpdates()
  assert.equal(f.states.length, 0)
  assert.deepEqual(f.calls.slice(1), [['dispose']])
})
