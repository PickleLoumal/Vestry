const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { EventEmitter } = require('node:events')
const { Module } = require('node:module')
const { buildSync } = require('esbuild')
const test = require('node:test')

test('polling does not stack dialogs and native installation waits for runtime shutdown', async () => {
  const updater = new EventEmitter()
  let downloads = 0, installs = 0, finishShutdown
  updater.downloadUpdate = async () => { downloads++ }
  updater.quitAndInstall = () => { installs++ }
  updater.checkForUpdates = async () => {}
  const dialogs = []
  const mod = new Module(path.resolve(__dirname, '../src/updater-fixture.cjs'))
  mod.filename = mod.id
  mod.paths = Module._nodeModulePaths(path.resolve(__dirname, '../src'))
  const realRequire = mod.require.bind(mod)
  mod.require = name => name === 'electron-updater' ? { autoUpdater: updater }
    : name === 'electron' ? { dialog: { showMessageBox: (_window, options) => new Promise(resolve => dialogs.push({ options, resolve })) } }
      : realRequire(name)
  mod._compile(buildSync({ entryPoints: [path.resolve(__dirname, '../src/updater.ts')], bundle: true,
    platform: 'node', format: 'cjs', write: false, external: ['electron', 'electron-updater'], logLevel: 'silent' }).outputFiles[0].text, mod.filename)
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-updater-lifecycle-'))
  const flush = () => new Promise(setImmediate)
  try {
    const controller = await mod.exports.setupAutoUpdater({ enabled: true, channel: 'beta', checkIntervalMinutes: 10 }, {},
      path.join(directory, 'updates.log'), error => { throw error }, () => {},
      () => new Promise(resolve => { finishShutdown = resolve }))
    updater.emit('update-available', { version: '0.2.97' })
    updater.emit('update-available', { version: '0.2.97' })
    assert.equal(dialogs.length, 1)
    dialogs[0].resolve({ response: 1 })
    await flush()
    assert.equal(downloads, 1)
    updater.emit('update-available', { version: '0.2.97' })
    updater.emit('update-downloaded', { version: '0.2.97' })
    updater.emit('update-downloaded', { version: '0.2.97' })
    assert.equal(dialogs.length, 2)
    dialogs[1].resolve({ response: 0 })
    await flush()
    assert.equal(installs, 0)
    controller.checkForUpdates()
    assert.equal(dialogs.length, 3, 'manual action can reopen the ready-to-install prompt')
    dialogs[2].resolve({ response: 1 })
    await flush()
    assert.equal(installs, 0, 'native updater cannot replace an app with its runtime still running')
    finishShutdown()
    await flush()
    assert.equal(installs, 1)
  } finally { fs.rmSync(directory, { recursive: true, force: true }) }
})
