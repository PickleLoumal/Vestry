const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs')
const path = require('node:path')
const { Module } = require('node:module')
const { EventEmitter } = require('node:events')
const ts = require('typescript')
const { buildSync } = require('esbuild')

// Execute the actual main-process startup, menu and IPC callbacks with a native
// Sparkle binding fixture. The production controller itself is not mocked.
function fixture(t, { packaged = true, enabled = true, failConfiguration = false, failures = failConfiguration ? 1 : 0 } = {}) {
  const root = path.resolve(__dirname, '..')
  const directory = fs.mkdtempSync(path.join(root, '.updater-startup-'))
  const source = ts.createSourceFile('main.ts', fs.readFileSync(path.join(root, 'src/main.ts'), 'utf8'), ts.ScriptTarget.Latest, true)
  const startup = source.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === 'startUpdaterAfterBootstrap')
  const startupState = source.statements.filter(node => ts.isVariableStatement(node) && node.declarationList.declarations.some(
    declaration => declaration.name.getText(source).startsWith('updaterStartup') || declaration.name.getText(source) === 'MAX_UPDATER_STARTUP_ATTEMPTS'))
  const check = source.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === 'checkForApplicationUpdates')
  const menuBuilder = source.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === 'installApplicationMenu')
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
      import { SentryEventPolicy } from '../../packages/telemetry/sentry-event-policy'
      const app = { name: 'Vestry', isPackaged: ${packaged}, getVersion: () => '0.4.0', getPath: () => ${JSON.stringify(directory)} }
      const process = { platform: ${JSON.stringify('darwin')}, resourcesPath: ${JSON.stringify(directory)}, execPath: '/Applications/Vestry.app/Contents/MacOS/Vestry' }
      const appConfig = { updates: { enabled: ${enabled}, channel: 'beta' } }
      let updaterController = null
      const errors = [], states = [], samples = []
      const desktopSentryPolicy = new SentryEventPolicy()
      let menus = 0, menu = [], desktopUpdateStatus = { phase: 'idle' }
      const Menu = { buildFromTemplate: template => template, setApplicationMenu: template => { menus++; menu = template } }
      const currentMenuBarPreferences = () => ({ enabled: false })
      const setMenuBarEnabled = () => {}, openFeedback = () => {}
      const dialog = { showMessageBox: async () => {} }
      const Sentry = { captureException: (error, scope) => {
        errors.push(String(error))
        const event = desktopSentryPolicy.beforeSend({
          ...scope, release: 'test', event_id: String(errors.length),
          exception: { values: [{ type: error.name, value: error.message }] }
        }, { originalException: error })
        if (event) samples.push(event)
      } }
      const win = { isDestroyed: () => false, webContents: { send() {} } }
      const getLiveMainWindow = () => win
      let stopping = false
      const runtimeIsStopping = () => stopping
      const updateE2E = null
      const writeUpdatePreferences = () => {}, updatePreferencesFile = () => ''
      let checks = 0, starts = 0, eventCallback
      let remainingFailures = ${failures}
      const nativePreferences = { autoCheck: false, autoDownload: false, channel: 'beta' }
      const nativeBinding = {
        start: (options, callback) => {
          starts++
          if (remainingFailures-- > 0) throw new Error('configuration unavailable')
          eventCallback = callback
          return JSON.stringify(nativePreferences)
        },
        getPreferences: () => JSON.stringify(nativePreferences),
        setPreferences: () => {},
        checkForUpdates: () => { checks++; eventCallback(JSON.stringify({ event: 'state', state: { phase: 'checking' } })) },
        install: () => {}, dispose: () => {},
      }
      const runtimeLifecycle = { shutdown: async () => {}, recover: async () => {} }
      const publishDesktopUpdateStatus = state => { states.push(state); desktopUpdateStatus = state }
      ${menuBuilder.getText(source)}
      const retries = new Map()
      const setTimeout = (callback, delay) => { const token = { unref() {} }; retries.set(token, { callback, delay }); return token }
      const clearTimeout = token => retries.delete(token)
      const currentUpdatePreferences = () => nativePreferences
      ${startupState.map(node => node.getText(source)).join('\n')}
      ${startup.getText(source).replace("require(path.join(process.resourcesPath, 'native', 'vestry-sparkle.node'))", 'nativeBinding')}
      ${check.getText(source)}
      export const start = startUpdaterAfterBootstrap
      export const check = checkForApplicationUpdates
      export const emit = event => eventCallback(JSON.stringify(event))
      export const updateMenu = () => { installApplicationMenu(); return menu[0].submenu.find(item => item.label?.includes('Update')) }
      export const stop = () => { stopping = true }
      export const retry = async () => { const next = retries.entries().next().value; if (next) { retries.delete(next[0]); next[1].callback(); await updaterStartup } }
      export const getPreferences = ${preferencesHandler.getText(source)}
      export const snapshot = () => ({ controller: updaterController, errors, states, menus, samples, starts, checks, delays: [...retries.values()].map(item => item.delay) })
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

test('installed app configures Sparkle through the production deferred loader', async t => {
  const probe = fixture(t)
  await probe.start()
  const { controller, errors, menus } = probe.snapshot()
  assert.deepEqual(errors, [])
  assert.equal(typeof controller?.checkForUpdates, 'function')
  assert.equal(menus, 1)
  assert.equal((await probe.getPreferences()).supported, true)
})

test('one native update failure is reported per cause until a completed check', async t => {
  const probe = fixture(t)
  await probe.start()
  const signatureError = { event: 'error', check: 'background', causes: [{ domain: 'SUSparkleErrorDomain', code: 3001 }] }
  for (let attempt = 0; attempt < 50; attempt++) {
    probe.emit({ ...signatureError, message: `Bad signature in temp path ${attempt}` })
    probe.emit({ event: 'state', state: { phase: 'checking' } })
  }
  probe.emit({ ...signatureError, message: 'Local filesystem denied installation',
    causes: [{ domain: 'SUSparkleErrorDomain', code: 4012 }] })
  const samples = probe.snapshot().samples
  assert.equal(samples.length, 2)
  assert.equal(samples[0].tags.cause_error_code, 'SUSparkleErrorDomain:3001')
  assert.doesNotMatch(JSON.stringify(samples), /temp path/)
  assert.equal(samples[0].tags.stage, 'desktop_update')
  assert.equal(samples[1].tags.cause_error_code, 'SUSparkleErrorDomain:4012')
  probe.emit({ event: 'recovered' })
  probe.emit({ ...signatureError, message: 'Signature failure after recovery' })
  assert.equal(samples.length, 3)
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
  assert.deepEqual(probe.snapshot().states, [{ phase: 'failed' }])
  assert.deepEqual(probe.snapshot().delays, [30_000])
  assert.equal(probe.updateMenu().enabled, true)
})

test('update menu retry and concurrent settings reads recover through one controller', async t => {
  const probe = fixture(t, { failConfiguration: true })
  await probe.start()
  const menu = probe.updateMenu()
  assert.equal(menu.label, 'Check for Updates…')
  assert.equal(menu.enabled, true)
  menu.click()
  const preferences = await probe.getPreferences()
  assert.equal(preferences.supported, true)
  assert.equal(probe.snapshot().checks, 1)
  assert.equal(probe.snapshot().errors.length, 1)
  assert.deepEqual(probe.snapshot().delays, [])
  const controller = probe.snapshot().controller
  await probe.start()
  assert.equal(probe.snapshot().controller, controller)
  assert.deepEqual(probe.snapshot().states, [{ phase: 'failed' }, { phase: 'idle' }, { phase: 'checking' }])
  assert.equal(probe.updateMenu().enabled, true, 'the native progress window can be reopened during a check')
})

test('background retry backs off and restores initialization without reopening the app', async t => {
  const probe = fixture(t, { failures: 2 })
  await probe.start()
  assert.deepEqual(probe.snapshot().delays, [30_000])
  await probe.retry()
  assert.deepEqual(probe.snapshot().delays, [60_000])
  await probe.retry()
  assert.ok(probe.snapshot().controller)
  assert.deepEqual(probe.snapshot().delays, [])
})

test('repeated settings reads respect backoff and manual checks can recover an exhausted startup', async t => {
  const probe = fixture(t, { failures: 5 })
  await probe.start()
  for (const delay of [30_000, 60_000, 120_000, 240_000]) {
    const started = probe.snapshot().starts
    assert.equal((await probe.getPreferences()).supported, false)
    assert.deepEqual(probe.snapshot().delays, [delay])
    assert.equal(probe.snapshot().starts, started)
    await probe.retry()
  }
  assert.deepEqual(probe.snapshot().delays, [])
  assert.equal(probe.snapshot().errors.length, 5)
  for (let attempt = 0; attempt < 10; attempt++) await probe.start()
  assert.equal(probe.snapshot().errors.length, 5)
  await probe.check()
  assert.equal(probe.snapshot().samples.length, 1)
  assert.equal(probe.snapshot().checks, 1)
})

test('a pending initialization retry cannot start updates during shutdown', async t => {
  const probe = fixture(t, { failConfiguration: true })
  await probe.start()
  probe.stop()
  await probe.retry()
  assert.equal(probe.snapshot().controller, null)
  await assert.rejects(probe.check(), /shutting down/)
  assert.equal(probe.snapshot().errors.length, 1)
})
