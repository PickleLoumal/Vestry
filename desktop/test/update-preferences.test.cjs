const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const load = require('./source-module.cjs')
const { normalizeUpdatePreferences, parseUpdatePreferences, readUpdatePreferences, writeUpdatePreferences } = load('update-preferences')

test('skipped versions survive restart independently for stable and beta channels', t => {
  const { readSkippedUpdateVersions, writeSkippedUpdateVersions } = load('update-preferences')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-update-skips-'))
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }))
  const file = path.join(directory, 'skipped-updates.json')
  writeSkippedUpdateVersions(file, { beta: '1.1.0', stable: '1.0.1' })
  assert.deepEqual(readSkippedUpdateVersions(file), { beta: '1.1.0', stable: '1.0.1' })
})

test('existing installations retain automatic updates and their configured channel', () => {
  assert.deepEqual(normalizeUpdatePreferences(null, 'stable'), { autoCheck: true, autoDownload: true, channel: 'stable' })
  assert.equal(normalizeUpdatePreferences({ channel: 'invalid' }, 'beta').channel, 'beta')
  assert.deepEqual(normalizeUpdatePreferences({ autoCheck: false, autoDownload: false, channel: 'stable' }, 'beta'),
    { autoCheck: false, autoDownload: false, channel: 'stable' })
})

test('update preferences persist across reads, with safe defaults for a damaged file', t => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-update-settings-'))
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }))
  const file = path.join(directory, 'update-preferences.json')
  const preferences = { autoCheck: false, autoDownload: false, channel: 'stable' }
  writeUpdatePreferences(file, preferences)
  assert.deepEqual(readUpdatePreferences(file, 'beta'), preferences)
  fs.writeFileSync(file, '{broken')
  assert.deepEqual(readUpdatePreferences(file, 'beta'), { autoCheck: true, autoDownload: true, channel: 'beta' })
})

test('IPC input must contain boolean switches and an allowed channel', () => {
  for (const input of [null, [], {}, { autoCheck: 'false', autoDownload: true, channel: 'stable' },
    { autoCheck: true, autoDownload: true, channel: 'https://example.com/feed' }]) {
    assert.throws(() => parseUpdatePreferences(input), /Invalid update preferences/)
  }
})

test('preload exposes update settings and manual checks through specific IPC channels', async () => {
  let api
  const calls = []
  load('preload', { electron: {
    contextBridge: { exposeInMainWorld: (_name, value) => { api = value } },
    ipcRenderer: { invoke: async (...args) => { calls.push(args); return null } },
  } })
  const preferences = { autoCheck: false, autoDownload: false, channel: 'stable' }
  await api.getUpdatePreferences()
  await api.setUpdatePreferences(preferences)
  await api.checkForUpdates()
  assert.deepEqual(calls, [
    ['update:preferences:get'], ['update:preferences:set', preferences], ['update:check'],
  ])
})
