const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs')
const path = require('node:path')
const { Module } = require('node:module')
const { EventEmitter } = require('node:events')
const ts = require('typescript')
const { buildSync } = require('esbuild')

// Execute the actual main-process startup and IPC callback, preserving native
// dynamic import of the real CommonJS electron-updater package. Mocking its
// exports (as controller tests do) hides the interop failure in installed apps.
function fixture(t, { packaged = true, enabled = true, failConfiguration = false } = {}) {
  const root = path.resolve(__dirname, '..')
  const directory = fs.mkdtempSync(path.join(root, '.updater-startup-'))
  const source = ts.createSourceFile('main.ts', fs.readFileSync(path.join(root, 'src/main.ts'), 'utf8'), ts.ScriptTarget.Latest, true)
  const startup = source.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === 'startUpdaterAfterBootstrap')
  const startupState = source.statements.find(node => ts.isVariableStatement(node) && node.declarationList.declarations.some(
    declaration => ['updaterStarted', 'updaterStartup'].includes(declaration.name.getText(source))))
  let preferencesHandler
  function visit(node) {
    if (ts.isCallExpression(node) && node.expression.getText(source) === 'registerTrustedIpcHandler' &&
      node.arguments[0]?.getText(source) === "'update:preferences:get'") preferencesHandler = node.arguments[1]
    ts.forEachChild(node, visit)
  }
  visit(source)
  assert.ok(startup && startupState && preferencesHandler)
  const electron = {
    app: { isPackaged: packaged, getVersion: () => '0.4.0', getPath: () => directory },
    autoUpdater: new EventEmitter(), powerMonitor: new EventEmitter(), dialog: {},
  }
  const originalLoad = Module._load
  Module._load = function (name, ...args) {
    return name === 'electron' ? electron : originalLoad.call(this, name, ...args)
  }
  const output = path.join(directory, 'probe.cjs')
  buildSync({
    stdin: { contents: `
      import * as path from 'node:path'
      const app = { isPackaged: ${packaged}, getPath: () => ${JSON.stringify(directory)} }
      const appConfig = { updates: { enabled: ${enabled}, channel: 'beta' } }
      let updaterController = null, manualUpdateCheck = null
      const errors = [], states = []
      let menus = 0
      const Sentry = { captureException: error => errors.push(String(error)) }
      const win = { isDestroyed: () => false }
      const getLiveMainWindow = () => win
      const runtimeIsStopping = () => false
      const probeUpdateConfig = null, updateE2E = null
      const runtimeLifecycle = { shutdown: async () => {}, recover: async () => {} }
      const publishDesktopUpdateStatus = state => states.push(state)
      const installApplicationMenu = () => { menus++ }
      let preferenceReads = 0
      const currentUpdatePreferences = () => {
        ${failConfiguration ? "if (preferenceReads++ === 0) throw new Error('configuration unavailable')" : ''}
        return { autoCheck: false, autoDownload: false, channel: 'beta' }
      }
      ${startupState.getText(source)}
      ${startup.getText(source)}
      export const start = startUpdaterAfterBootstrap
      export const getPreferences = ${preferencesHandler.getText(source)}
      export const snapshot = () => ({ controller: updaterController, errors, states, menus })
    `, resolveDir: path.join(root, 'src'), loader: 'ts' },
    bundle: true, platform: 'node', format: 'cjs', target: 'node20',
    external: ['electron', 'electron-updater', 'semver'], outfile: output, logLevel: 'silent',
  })
  const probe = require(output)
  t.after(() => {
    probe.snapshot().controller?.dispose()
    Module._load = originalLoad
    fs.rmSync(directory, { recursive: true, force: true })
  })
  return probe
}

test('installed app configures the real updater through the production deferred loader', async t => {
  const probe = fixture(t)
  await probe.start()
  const { controller, errors, menus } = probe.snapshot()
  assert.deepEqual(errors, [])
  assert.equal(typeof controller?.checkForUpdates, 'function')
  assert.equal(menus, 1)
  assert.equal((await probe.getPreferences()).supported, true)
})

test('settings requested during startup wait for the same initialization', async t => {
  const probe = fixture(t)
  const starting = probe.start()
  const preferences = await probe.getPreferences()
  await starting
  assert.equal(preferences.supported, true)
  assert.equal(probe.snapshot().menus, 1)
})

test('development and policy-disabled installations identify why updates are unavailable', async t => {
  for (const [options, reason] of [
    [{ packaged: false }, 'development'], [{ enabled: false }, 'disabled'],
  ]) {
    await t.test(reason, async t => {
      const probe = fixture(t, options)
      const preferences = await probe.getPreferences()
      assert.equal(preferences.supported, false)
      assert.equal(preferences.unavailableReason, reason)
    })
  }
})

test('initialization failure is reported as a service failure in an installed app', async t => {
  const probe = fixture(t, { failConfiguration: true })
  const preferences = await probe.getPreferences()
  assert.equal(preferences.supported, false)
  assert.equal(preferences.unavailableReason, 'initialization-failed')
  assert.match(probe.snapshot().errors[0], /configuration unavailable/)
})
