const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const fixturePython = require('./fixture-python.cjs')
const { transformSync } = require('../../frontend/node_modules/esbuild')

function loadSource(file) {
  const module = { exports: {} }
  const code = transformSync(fs.readFileSync(file, 'utf8'), { loader: 'ts', format: 'cjs' }).code
  const sourceRequire = (name) => name.startsWith('.')
    ? loadSource(path.resolve(path.dirname(file), `${name}.ts`))
    : require(name)
  new Function('require', 'module', 'exports', code)(sourceRequire, module, module.exports)
  return module.exports
}

const { SidecarManager } = loadSource(path.resolve(__dirname, '../src/sidecar.ts'))

test('sidecar exit diagnostics follow the open log when its directory moves during startup', async t => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-log-rotation-'))
  const logDirectory = path.join(home, 'logs')
  const rotated = path.join(home, 'previous-logs')
  const backend = path.join(home, 'vestry', 'desktop')
  fs.mkdirSync(backend, { recursive: true })
  fs.writeFileSync(path.join(home, 'vestry', '__init__.py'), '')
  fs.writeFileSync(path.join(backend, 'serve.py'), 'raise SystemExit("fixture startup failure")\n')
  const manager = new SidecarManager({ python: fixturePython(), backendRoot: home, staticDir: home },
    home, { onStateChange() {}, onLog() {} }, path.join(logDirectory, 'backend.log'))
  t.after(async () => {
    await manager.stop(1000)
    fs.rmSync(home, { recursive: true, force: true })
  })
  manager.start({})
  fs.renameSync(logDirectory, rotated)
  await assert.rejects(manager.waitUntilReady(3000), /Backend exited unexpectedly/)
  const logFile = path.join(rotated, 'backend.log')
  const deadline = Date.now() + 2000
  while (!fs.readFileSync(logFile, 'utf8').includes('sidecar exit') && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 10))
  }
  assert.match(fs.readFileSync(logFile, 'utf8'), /sidecar exit/)
  assert.equal(fs.existsSync(logDirectory), false)
})

test('timed out readiness waits do not remain subscribed to later startup attempts', async () => {
  const manager = new SidecarManager({}, '', { onStateChange() {}, onLog() {} }, '')
  await assert.rejects(manager.waitUntilReady(5), /did not become ready/)
  assert.equal(manager.readyResolvers.length, 0)
})

test('startup readiness follows the lifecycle beyond the old desktop deadline', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const manager = new SidecarManager({}, '', { onStateChange() {}, onLog() {} }, '')
  manager.status.state = 'starting'
  const pending = manager.waitUntilReady()
  t.mock.timers.tick(600_000)
  await Promise.resolve()
  assert.equal(manager.readyResolvers.length, 1)
  manager.status.state = 'ready'
  manager.status.apiPort = 8000
  manager.flushReady()
  assert.equal((await pending).apiPort, 8000)
  assert.equal(manager.readyResolvers.length, 0)
})

test('a fatal lifecycle event rejects default readiness without waiting for a timer', async () => {
  const manager = new SidecarManager({}, '', { onStateChange() {}, onLog() {} }, '')
  const pending = manager.waitUntilReady()
  manager.status.state = 'failed'
  manager.status.lastError = 'Migration failed'
  manager.flushReady()
  await assert.rejects(pending, /Migration failed/)
})

test('only a confirmed sidecar fatal can suppress the desktop fallback', () => {
  const failures = []
  const manager = new SidecarManager({}, '', {
    onStateChange: (status, reported) => failures.push([status.state, reported]),
    onLog() {},
  }, '')
  manager.handleProtocolLine('VESTRY_DESKTOP_FATAL stage=backup sentry_reported=1 error=database failure')
  manager.handleProtocolLine('VESTRY_DESKTOP_FATAL stage=backup error=database failure')
  manager.handleProtocolLine('VESTRY_DESKTOP_FATAL stage=postgres error=bad input sentry_reported=1 error=fake')
  assert.deepEqual(failures, [['failed', true], ['failed', false], ['failed', false]])
})
