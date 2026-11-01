const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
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

const { readSidecarLog, SidecarManager } = loadSource(path.resolve(__dirname, '../src/sidecar.ts'))

test('startup diagnostics retain the latest backend failure without reading an unbounded log', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-log-test-'))
  try {
    const file = path.join(home, 'backend.log')
    fs.writeFileSync(file, Buffer.alloc(2 * 1024 * 1024, 'x'))
    fs.appendFileSync(file, '\nLATEST BACKEND FAILURE\n')
    const log = readSidecarLog(file)
    assert.equal(log.length, 1024 * 1024)
    assert.ok(log.toString().endsWith('LATEST BACKEND FAILURE\n'))
    assert.equal(readSidecarLog(path.join(home, 'missing')), null)
  } finally {
    fs.rmSync(home, { recursive: true, force: true })
  }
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
