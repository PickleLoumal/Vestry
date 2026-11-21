const assert = require('node:assert/strict')
const test = require('node:test')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const { EventEmitter } = require('node:events')
const { PassThrough } = require('node:stream')
const { transformSync } = require('../../frontend/node_modules/esbuild')

// Exercise current TypeScript directly without building desktop artifacts.
function compile(source) {
  return transformSync(source, { loader: 'ts', format: 'cjs' }).code
}
function functionSource(source, name) {
  const start = source.indexOf(`function ${name}(`)
  assert.ok(start >= 0)
  return source.slice(start, source.indexOf('\n}', start) + 2)
}
function mainFixture() {
  const source = readFileSync(path.join(__dirname, '../src/main.ts'), 'utf8')
  const start = source.indexOf("  registerTrustedIpcHandler('data-backup:status:get'")
  const end = source.indexOf('  registerTrustedIpcHandler(DESKTOP_NAVIGATION_CHANNELS.getState', start)
  assert.ok(start >= 0 && end > start)
  const handlers = new Map()
  const events = []
  let live = true
  let stopping = false
  const win = { webContents: { isDestroyed: () => false, send: (_channel, status) => events.push(status) }, loadURL: async () => {} }
  const sidecar = {
    exportEncryptedBackup: async (_file, _passphrase, _version, progress) => { progress('encrypting'); progress('verifying') },
    verifyEncryptedBackup: async () => {},
    restoreEncryptedBackup: async (_file, _passphrase, _version, _env, progress) => { progress('safety-snapshot'); progress('restoring-databases'); progress('restarting') },
    getStatus: () => ({ apiPort: 8642 }),
  }
  const dialog = {
    showSaveDialog: async () => ({ canceled: false, filePath: '/tmp/export' }),
    showOpenDialog: async () => ({ canceled: false, filePaths: ['/tmp/restore.vestrybackup'] }),
    showMessageBox: async () => ({ response: 1 }),
  }
  const code = `
    let desktopBackupStatus = { phase: 'idle', sequence: 0 }
    const { win, sidecar, dialog, handlers, getLiveMainWindow, path, randomBytes, runtimeIsStopping } = deps
    const app = { getPath: () => '/tmp', getVersion: () => '1.2.3' }
    const registerTrustedIpcHandler = (channel, handler) => handlers.set(channel, handler)
    ${functionSource(source, 'assertRuntimeAvailable')}
    const sidecarEnvironment = () => ({})
    const getAppUrl = () => 'http://127.0.0.1:8642/chat'
    ${functionSource(source, 'validateBackupPassphrase')}
    ${functionSource(source, 'publishBackupStatus')}
    ${source.slice(start, end)}
  `
  new Function('deps', compile(code))({ win, sidecar, dialog, handlers, path,
    randomBytes: require('node:crypto').randomBytes, getLiveMainWindow: () => live ? win : null,
    runtimeIsStopping: () => stopping })
  return { events, win, sidecar, dialog, closeWindow: () => { live = false }, stopRuntime: () => { stopping = true },
    invoke: (channel, ...args) => handlers.get(`data-backup:${channel}`)({}, ...args) }
}
const passphrase = 'correct horse battery staple'

test('export publishes real stages, keeps the runtime lock, and acknowledges only terminal status', async () => {
  const f = mainFixture()
  let select
  f.dialog.showSaveDialog = () => new Promise((resolve) => { select = resolve })
  const pending = f.invoke('export', passphrase)
  const running = f.invoke('status:get')
  assert.equal(running.stage, 'choosing-file')
  f.invoke('status:ack', running.operationId)
  assert.equal(f.invoke('status:get').phase, 'running')
  await assert.rejects(f.invoke('restore', passphrase), /runtime operation/)
  select({ canceled: false, filePath: '/tmp/export' })
  assert.deepEqual(await pending, { status: 'saved', filename: 'export.vestrybackup' })
  assert.deepEqual(f.events.map((status) => status.stage), ['choosing-file', 'snapshot', 'encrypting', 'verifying', 'verifying'])
  const completed = f.invoke('status:get')
  assert.equal(completed.phase, 'completed')
  f.invoke('status:ack', 'wrong-operation')
  assert.equal(f.invoke('status:get').phase, 'completed')
  f.invoke('status:ack', completed.operationId)
  assert.equal(f.invoke('status:get').phase, 'idle')
})

test('restore retains progress through renderer reload and publishes completion afterward', async () => {
  const f = mainFixture()
  let loaded
  f.win.loadURL = () => new Promise((resolve) => { loaded = resolve })
  const pending = f.invoke('restore', passphrase)
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(f.invoke('status:get').stage, 'reloading')
  loaded()
  assert.deepEqual(await pending, { status: 'restored', filename: 'restore.vestrybackup' })
  assert.equal(f.invoke('status:get').phase, 'completed')
})

test('cancelled selection/confirmation never restores data and settles the notification', async () => {
  for (const cancelSelection of [true, false]) {
    const f = mainFixture()
    let verified = false
    f.sidecar.verifyEncryptedBackup = async () => { verified = true }
    f.sidecar.restoreEncryptedBackup = async () => { assert.fail('cancelled restore must not execute') }
    if (cancelSelection) f.dialog.showOpenDialog = async () => ({ canceled: true, filePaths: [] })
    else f.dialog.showMessageBox = async () => ({ response: 0 })
    assert.deepEqual(await f.invoke('restore', passphrase), { status: 'cancelled' })
    assert.equal(verified, !cancelSelection)
    assert.equal(f.invoke('status:get').phase, 'cancelled')
  }
})

test('quit during selection or confirmation cannot start a later database operation', async () => {
  for (const mode of ['export', 'restore']) {
    const f = mainFixture()
    if (mode === 'export') f.dialog.showSaveDialog = async () => {
      f.stopRuntime()
      return { canceled: false, filePath: '/tmp/export' }
    }
    else f.dialog.showMessageBox = async () => { f.stopRuntime(); return { response: 1 } }
    f.sidecar.exportEncryptedBackup = async () => assert.fail('export started after quit')
    f.sidecar.restoreEncryptedBackup = async () => assert.fail('restore started after quit')
    assert.equal((await f.invoke(mode, passphrase)).status, 'failed')
    assert.match(f.invoke('status:get').error, /shutting down/)
  }
})

test('helper failures settle status, release the lock, and renderer loss does not abort export', async () => {
  const f = mainFixture()
  f.sidecar.verifyEncryptedBackup = async () => { throw new Error('Incorrect passphrase') }
  assert.deepEqual(await f.invoke('restore', passphrase), { status: 'failed' })
  assert.equal(f.invoke('status:get').error, 'Incorrect passphrase')
  f.win.webContents.send = () => { throw new Error('Renderer gone') }
  assert.equal((await f.invoke('export', passphrase)).status, 'saved')
  assert.equal(f.invoke('status:get').phase, 'completed')
})

function sidecarFixture() {
  let child
  const contracts = { exports: {} }
  new Function('module', 'exports', compile(readFileSync(path.join(__dirname, '../../packages/runtime-contracts/src/desktop-backup.ts'), 'utf8')))(contracts, contracts.exports)
  const compiled = { exports: {} }
  new Function('require', 'module', 'exports', compile(readFileSync(path.join(__dirname, '../src/sidecar.ts'), 'utf8')))(
    (name) => {
      if (name.includes('desktop-backup')) return contracts.exports
      if (name === 'node:child_process') return { ...require(name), spawn: () => {
        child = new EventEmitter()
        child.stdout = new PassThrough(); child.stderr = new PassThrough(); child.stdin = new PassThrough()
        child.kill = () => {}
        return child
      } }
      return require(name)
    }, compiled, compiled.exports
  )
  const manager = new compiled.exports.SidecarManager({ python: 'fixture', backendRoot: '/tmp' }, '/tmp', { onStateChange: () => {}, onLog: () => {} }, '/tmp/fixture.log')
  return { manager, child: () => child }
}

test('helper progress survives split JSON lines, ignores unknown stages, and preserves final/error results', async () => {
  const f = sidecarFixture()
  const stages = []
  const pending = f.manager.runBackupHelper('export', [], passphrase, (stage) => stages.push(stage))
  const child = f.child()
  child.stdout.write('{"event":"backup-pro')
  child.stdout.write('gress","stage":"encrypting"}\n{"event":"backup-progress","stage":"invented"}\n')
  child.stdout.end('{"ok":true}\n')
  child.emit('close', 0)
  assert.equal((await pending).ok, true)
  assert.deepEqual(stages, ['encrypting'])
  const failed = f.manager.runBackupHelper('restore', [], passphrase)
  f.child().stderr.end('{"ok":false,"error":"Restore failed"}\n')
  f.child().emit('close', 1)
  await assert.rejects(failed, /Restore failed/)
})

test('restore restarts the backend before returning a helper failure', async () => {
  const f = sidecarFixture()
  const calls = []
  f.manager.child = {}; f.manager.ownsChild = true
  f.manager.verifyEncryptedBackup = async () => { assert.fail('duplicate verification') }
  f.manager.stop = async () => { assert.equal(f.manager.isDataOperationActive(), true); calls.push('stop') }
  f.manager.runBackupHelper = async () => { assert.equal(f.manager.isDataOperationActive(), true); calls.push('restore'); throw new Error('Rollback completed') }
  f.manager.start = () => { calls.push('start') }
  f.manager.waitUntilReady = async timeout => {
    assert.equal(f.manager.isDataOperationActive(), false)
    assert.equal(timeout, 25_000)
    calls.push('ready')
  }
  const stages = []
  await assert.rejects(f.manager.restoreEncryptedBackup('/tmp/fixture', passphrase, '1.2.3', {}, (stage) => stages.push(stage)), /Rollback completed/)
  assert.deepEqual(calls, ['stop', 'restore', 'start', 'ready'])
  assert.deepEqual(stages, ['stopping', 'restarting'])
})

for (const failure of ['timeout', 'spawn-error']) {
  test(`restore keeps ownership until helper close after ${failure}`, async t => {
    t.mock.timers.enable({ apis: ['setTimeout'] })
    const f = sidecarFixture()
    const calls = []
    f.manager.child = {}; f.manager.ownsChild = true
    f.manager.stop = async () => { calls.push('stop') }
    f.manager.start = () => { calls.push('start') }
    f.manager.waitUntilReady = async () => { calls.push('ready') }
    let settled = false
    const result = f.manager.restoreEncryptedBackup('synthetic', passphrase, '0.0.0', {})
      .then(() => { settled = true; return null }, error => { settled = true; return error })
    await Promise.resolve()
    const child = f.child()
    const signals = []
    child.kill = signal => { signals.push(signal); return true }
    if (failure === 'timeout') t.mock.timers.tick(15 * 60 * 1000)
    else child.emit('error', new Error('Synthetic spawn failure'))
    await Promise.resolve(); await Promise.resolve(); await Promise.resolve()
    assert.equal(settled, false)
    assert.equal(f.manager.isDataOperationActive(), true)
    assert.deepEqual(calls, ['stop'])
    assert.deepEqual(signals, failure === 'timeout' ? ['SIGKILL'] : [])
    child.emit('close', null)
    assert.match((await result).message, failure === 'timeout' ? /timed out/ : /Synthetic spawn failure/)
    assert.equal(f.manager.isDataOperationActive(), false)
    assert.deepEqual(calls, ['stop', 'start', 'ready'])
    t.mock.timers.tick(15 * 60 * 1000)
    assert.deepEqual(signals, failure === 'timeout' ? ['SIGKILL'] : [])
  })
}

for (const [name, dependency, alive] of [
  ['waitForSessionToExit', 'readSessionProcessGroups', async () => [1]],
  ['waitForProcessGroupToExit', 'processGroupExists', () => true],
  ['waitForProcessesToExit', 'processExists', () => true],
  ['waitForPortToClose', 'isPortListening', async () => true],
]) {
  test(`${name} expires independently of wall-clock changes`, async () => {
    const source = readFileSync(path.join(__dirname, '../src/sidecar.ts'), 'utf8')
    const compiled = { exports: {} }
    let elapsed = 0
    new Function('module', 'exports', 'performance', 'Date', 'setTimeout', dependency,
      compile(`export async ${functionSource(source, name)}`))(
      compiled, compiled.exports, { now: () => { elapsed += 5; return elapsed } },
      { now: () => assert.fail('shutdown deadlines must not depend on wall time') },
      callback => callback(), alive,
    )
    const args = name === 'waitForSessionToExit' ? ['fixture', 1, 20]
      : name === 'waitForProcessesToExit' ? [[1], 20] : [1, 20]
    assert.equal(await compiled.exports[name](...args), false)
    assert.ok(elapsed >= 20 && elapsed < 100)
  })
}
