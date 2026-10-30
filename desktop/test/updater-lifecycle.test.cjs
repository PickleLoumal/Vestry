const assert = require('node:assert/strict')
const test = require('node:test')
const { EventEmitter } = require('node:events')
const fs = require('node:fs'), os = require('node:os'), path = require('node:path')
const load = require('./source-module.cjs')
const flush = async () => { for (let i = 0; i < 6; i++) await new Promise(setImmediate) }
async function fixture(t, { prepare, recover, install, preferences, nativeUI = false, skippedVersions = {} } = {}) {
  const updater = new EventEmitter(), native = new EventEmitter(), power = new EventEmitter()
  native.getFeedURL = () => 'http://127.0.0.1:32123/'
  const states = [], dialogs = [], errors = []
  const counts = { checks: 0, downloads: 0, stopped: 0, recovered: 0, installs: 0 }
  const channels = []
  const views = [], saved = [], skipped = []
  let act, hidden = 0
  updater.checkForUpdates = async () => { counts.checks++; updater.emit('update-available', { version: '1.1.0' }); return null }
  updater.downloadUpdate = async () => { counts.downloads++ }
  updater.quitAndInstall = () => { counts.installs++; install?.(updater) }
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-updater-'))
  const { setupAutoUpdater } = load('updater', { 'electron-updater': {
    autoUpdater: updater, CancellationToken: require('builder-util-runtime').CancellationToken,
  }, electron: {
    autoUpdater: native, powerMonitor: power, dialog: { showMessageBox: async (_win, options) => { dialogs.push(options); return { response: 0 } } },
  } })
  const controller = await setupAutoUpdater({ enabled: true, channel: 'beta' }, { isDestroyed: () => false },
    path.join(directory, 'updates.log'), e => errors.push(e), s => states.push(s),
    async () => { counts.stopped++; await prepare?.() }, async () => { counts.recovered++; await recover?.() },
    preferences || nativeUI ? {
      preferences: preferences ?? { autoCheck: true, autoDownload: true, channel: 'beta' },
      configureChannel: channel => channels.push(channel),
      ...(nativeUI ? { nativeUI: {
        currentVersion: '1.0.0', skippedVersions,
        saveSkippedVersions: value => skipped.push(value), savePreferences: value => saved.push(value),
        create: callback => {
          act = callback
          return { render: (model, show) => views.push({ ...model, show }), hide: () => { hidden++ }, dispose() {} }
        },
      } } : {}),
    } : undefined)
  t.after(() => { controller.dispose(); fs.rmSync(directory, { recursive: true, force: true }) })
  async function downloaded() { controller.checkForUpdates(); await flush(); updater.emit('update-downloaded', { version: '1.1.0' }) }
  async function ready() { await downloaded(); native.emit('update-downloaded', {}, '', '1.1.0', new Date(), 'http://127.0.0.1:32123/current.zip'); await flush() }
  return { updater, native, power, states, dialogs, errors, counts, channels, controller, downloaded, ready,
    views, saved, skipped, act: action => act(action), hidden: () => hidden }
}

test('native manual check presents notes before downloading, progress and native-ready before install', async t => {
  const f = await fixture(t, { nativeUI: true })
  f.updater.checkForUpdates = async () => {
    f.counts.checks++
    f.updater.emit('update-available', { version: '1.1.0', releaseNotes: '## Improvements\n\n完整说明' })
  }
  f.controller.checkForUpdates(); await flush()
  assert.equal(f.updater.autoDownload, false)
  assert.equal(f.counts.downloads, 0)
  assert.equal(f.views.at(-1).state.phase, 'available')
  assert.match(f.views.at(-1).releaseNotes, /完整说明/)
  assert.ok(f.views.some(view => view.show === 'foreground' && view.state.phase === 'checking'))
  f.act({ action: 'download' }); await flush()
  assert.equal(f.counts.downloads, 1)
  f.updater.emit('download-progress', { percent: 50, transferred: 50, total: 100 })
  assert.equal(f.views.at(-1).state.transferred, 50)
  f.controller.checkForUpdates()
  assert.equal(f.views.at(-1).show, 'foreground')
  assert.equal(f.counts.downloads, 1)
  f.updater.emit('update-downloaded', { version: '1.1.0' })
  if (process.platform === 'darwin') {
    f.act({ action: 'install' }); await flush()
    assert.equal(f.counts.installs, 0)
  }
  f.native.emit('update-downloaded', {}, '', '1.1.0', new Date(), 'http://127.0.0.1:32123/current.zip')
  assert.equal(f.views.at(-1).state.phase, 'ready')
  f.act({ action: 'install' }); await flush()
  assert.equal(f.counts.installs, 1)
  assert.equal(f.counts.stopped, 1)
})

test('native cancellation cancels the transfer without a failure or automatic restart', async t => {
  const f = await fixture(t, { nativeUI: true })
  f.updater.downloadUpdate = token => {
    f.counts.downloads++
    return token.createPromise(() => {})
  }
  f.controller.checkForUpdates(); await flush()
  f.act({ action: 'download' }); await flush()
  f.act({ action: 'cancel' }); await flush()
  assert.equal(f.states.at(-1).phase, 'available')
  assert.equal(f.hidden(), 1)
  assert.deepEqual(f.errors, [])
  assert.equal(f.counts.downloads, 1)
  assert.equal(f.views.at(-1).show, undefined)
  f.controller.checkForUpdates()
  f.act({ action: 'download' }); await flush()
  assert.equal(f.counts.downloads, 2)
  f.act({ action: 'cancel' }); await flush()
})

test('dismissing a pending native check suppresses its later prompt and download', async t => {
  const f = await fixture(t, { nativeUI: true })
  let resolve
  f.updater.checkForUpdates = () => new Promise(done => { resolve = done })
  f.controller.checkForUpdates()
  f.act({ action: 'cancel' })
  f.updater.emit('update-available', { version: '1.1.0' })
  resolve(); await flush()
  assert.equal(f.counts.downloads, 0)
  assert.equal(f.views.at(-1).show, undefined)
  f.controller.checkForUpdates()
  assert.equal(f.views.at(-1).show, 'foreground')
})

test('native background downloads respect persisted skips; manual checks override the prompt suppression', async t => {
  const f = await fixture(t, { nativeUI: true, skippedVersions: { beta: '1.1.0' } })
  f.power.emit('resume'); await flush()
  assert.equal(f.counts.downloads, 0)
  assert.equal(f.views.filter(view => view.show).length, 0)
  f.controller.checkForUpdates()
  assert.equal(f.views.at(-1).show, 'foreground')
  f.act({ action: 'skip' })
  assert.deepEqual(f.skipped, [{ beta: '1.1.0' }])
  assert.equal(f.hidden(), 1)
})

test('native automatic download and ready prompt share the existing updater', async t => {
  const f = await fixture(t, { nativeUI: true })
  f.power.emit('resume'); await flush()
  assert.equal(f.counts.downloads, 1)
  assert.equal(f.views.filter(view => view.show).length, 0)
  f.updater.emit('update-downloaded', { version: '1.1.0' })
  f.native.emit('update-downloaded', {}, '', '1.1.0', new Date(), 'http://127.0.0.1:32123/current.zip')
  assert.equal(f.views.at(-1).state.phase, 'ready')
  assert.equal(f.views.at(-1).show, 'background')
  f.act({ action: 'later' })
  assert.equal(f.counts.installs, 0)
  f.controller.checkForUpdates()
  assert.equal(f.views.at(-1).show, 'foreground')
  assert.equal(f.counts.checks, 1)
})

test('native preference changes persist without starting a manual download', async t => {
  const f = await fixture(t, { nativeUI: true, preferences: { autoCheck: true, autoDownload: false, channel: 'stable' } })
  f.controller.checkForUpdates(); await flush()
  f.act({ action: 'autoDownload', value: true })
  assert.deepEqual(f.saved, [{ autoCheck: true, autoDownload: true, channel: 'stable' }])
  assert.equal(f.views.at(-1).autoDownload, true)
  assert.equal(f.counts.downloads, 0)
  assert.equal(f.updater.autoDownload, false)
})

test('downloads automatically, distinguishes native staging, never stops runtime before ready', async t => {
  const f = await fixture(t)
  assert.equal(f.updater.autoDownload, true); assert.equal(f.updater.autoInstallOnAppQuit, true)
  await f.downloaded()
  assert.equal(f.states.at(-1).phase, process.platform === 'darwin' ? 'staging' : 'ready')
  assert.equal(f.dialogs.length, 0); assert.equal(f.counts.stopped, 0)
  if (process.platform === 'darwin') {
    await f.controller.install(); assert.equal(f.counts.installs, 0)
    f.native.emit('update-downloaded', {}, '', '', new Date(), 'http://127.0.0.1:31111/stale.zip')
    assert.equal(f.states.at(-1).phase, 'staging')
    f.native.emit('update-downloaded', {}, '', '1.0.9', new Date(), 'http://127.0.0.1:32123/current.zip'); assert.equal(f.states.at(-1).phase, 'staging')
  }
  f.native.emit('update-downloaded', {}, '', '1.1.0', new Date(), 'http://127.0.0.1:32123/current.zip')
  await f.controller.install()
  assert.equal(f.counts.stopped, 1); assert.equal(f.counts.installs, 1)
  assert.equal(f.counts.checks, 1, 'restart must not make another network request')
})

test('single flight and repeated ready events cannot cause duplicate installs', async t => {
  let release
  const f = await fixture(t, { prepare: () => new Promise(resolve => { release = resolve }) })
  await f.ready()
  const first = f.controller.install(), second = f.controller.install()
  assert.equal(first, second)
  f.updater.emit('update-downloaded', { version: '1.1.0' })
  f.native.emit('update-downloaded', {}, '', '1.1.0', new Date(), 'http://127.0.0.1:32123/current.zip')
  release(); await first
  await f.controller.install()
  assert.equal(f.counts.installs, 1)
})

test('asynchronous native install error restores runtime and permits retry', async t => {
  const f = await fixture(t, { install: updater => setImmediate(() => updater.emit('error', new Error('native failed'))) })
  await f.ready(); await f.controller.install(); await flush()
  assert.equal(f.states.at(-1).phase, 'failed'); assert.equal(f.counts.recovered, 1)
  f.controller.checkForUpdates(); await flush()
  assert.equal(f.counts.checks, 2)
})

test('drain rejection never invokes native installation and recovers', async t => {
  const f = await fixture(t, { prepare: async () => { throw new Error('busy') } })
  await f.ready(); await f.controller.install(); await flush()
  assert.equal(f.counts.installs, 0); assert.equal(f.counts.recovered, 1)
})

test('native preparation error leaves runtime running; a rejected check is retryable', async t => {
  const f = await fixture(t)
  await f.downloaded(); f.updater.emit('error', new Error('staging failure')); await flush()
  assert.equal(f.counts.recovered, 0); assert.equal(f.counts.stopped, 0)
  f.updater.checkForUpdates = async () => { f.counts.checks++; throw new Error('offline') }
  f.controller.checkForUpdates(); await flush()
  assert.equal(f.states.at(-1).phase, 'failed'); assert.equal(f.counts.checks, 2)
  f.controller.dispose(); f.power.emit('resume'); f.updater.emit('update-available', { version: '2.0.0' })
  assert.equal(f.states.at(-1).phase, 'failed')
})

test('disabling automatic checks suppresses wake checks while allowing manual checks', async t => {
  const preferences = { autoCheck: false, autoDownload: false, channel: 'stable' }
  const f = await fixture(t, { preferences })
  f.power.emit('resume'); await flush()
  assert.equal(f.counts.checks, 0)
  f.controller.checkForUpdates(); await flush()
  assert.equal(f.counts.checks, 1)
  assert.equal(f.states.at(-1).phase, 'available')
  assert.equal(f.counts.downloads, 0)
  f.controller.checkForUpdates(); await flush()
  assert.equal(f.counts.downloads, 1)
  assert.equal(f.states.at(-1).phase, 'downloading')
  assert.equal(f.counts.checks, 1, 'manual download uses the selected candidate')
})

test('automatic checks can discover an update without downloading it', async t => {
  const f = await fixture(t, { preferences: { autoCheck: true, autoDownload: false, channel: 'beta' } })
  f.power.emit('resume'); await flush()
  assert.equal(f.counts.checks, 1)
  assert.equal(f.states.at(-1).phase, 'available')
  assert.equal(f.updater.autoDownload, false)
  f.controller.setPreferences({ autoCheck: true, autoDownload: true, channel: 'beta' })
  await flush()
  assert.equal(f.counts.downloads, 1)
})

test('release channel selection invalidates an undownloaded candidate and never allows downgrade', async t => {
  const f = await fixture(t, { preferences: { autoCheck: true, autoDownload: false, channel: 'beta' } })
  f.controller.checkForUpdates(); await flush()
  f.controller.setPreferences({ autoCheck: true, autoDownload: false, channel: 'stable' })
  assert.deepEqual(f.channels, ['beta', 'stable'])
  assert.equal(f.updater.channel, 'latest')
  assert.equal(f.updater.allowPrerelease, false)
  assert.equal(f.updater.allowDowngrade, false)
  assert.equal(f.states.at(-1).phase, 'idle')
  f.controller.checkForUpdates(); await flush()
  assert.equal(f.counts.checks, 2)
  assert.equal(f.counts.downloads, 0)
})

test('channel cannot change during download or after native preparation', async t => {
  const f = await fixture(t)
  await f.downloaded()
  assert.throws(() => f.controller.setPreferences({ autoCheck: true, autoDownload: true, channel: 'stable' }), /current update/)
  f.native.emit('update-downloaded', {}, '', '1.1.0', new Date(), 'http://127.0.0.1:32123/current.zip')
  assert.throws(() => f.controller.setPreferences({ autoCheck: true, autoDownload: true, channel: 'stable' }), /current update/)
})


test('native update failure plus replaced bundle still permits ordinary Quit', async t => {
  const { RuntimeLifecycle, bindQuitLifecycle } = load('runtime-lifecycle')
  let stopped = 0, recoveryAttempts = 0, exited = 0
  const life = new RuntimeLifecycle({ check() {}, prepare: async () => {},
    stop: async () => { stopped++ }, forceStop: async () => {}, warning() {},
    recover: async () => { recoveryAttempts++; throw Error('The application bundle changed') },
  })
  const f = await fixture(t, { prepare: () => life.shutdown('update'), recover: () => life.recover(),
    install: updater => setImmediate(() => updater.emit('error', Error('native failed'))) })
  await f.ready(); await f.controller.install(); await flush()
  assert.equal(life.phase, 'failed'); assert.equal(recoveryAttempts, 1)
  assert.ok(f.dialogs.some(dialog => dialog.message.includes('Quit Vestry')))
  const app = new EventEmitter()
  app.quit = () => {
    const event = { prevented: false, preventDefault() { this.prevented = true } }
    app.emit('before-quit', event)
    if (!event.prevented) exited++
  }
  bindQuitLifecycle(app, life, async error => assert.fail(error))
  app.quit(); await flush()
  assert.equal(exited, 1); assert.equal(stopped, 2); assert.equal(recoveryAttempts, 1)
})
