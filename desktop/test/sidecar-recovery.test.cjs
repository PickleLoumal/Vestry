const assert = require('node:assert/strict')
const fixturePython = require('./fixture-python.cjs')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const http = require('node:http')
const { setTimeout: delay } = require('node:timers/promises')
const test = require('node:test')

async function fixture() {
  const { SidecarManager, findAvailableLoopbackPort } = require('./source-module.cjs')('sidecar')
  const port = await findAvailableLoopbackPort()
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-recovery-'))
  const packageDirectory = path.join(directory, 'vestry/desktop')
  fs.mkdirSync(packageDirectory, { recursive: true })
  fs.writeFileSync(path.join(directory, 'vestry/__init__.py'), '')
  fs.writeFileSync(path.join(packageDirectory, '__init__.py'), '')
  fs.writeFileSync(path.join(packageDirectory, 'serve.py'), `
from pathlib import Path
import sys
import time
root = Path.cwd()
with (root / 'starts').open('a') as log:
    log.write('start\\n')
while not (root / 'release').exists():
    time.sleep(0.01)
if (root / 'fail').exists():
    sys.exit(7)
print('VESTRY_DESKTOP_READY port=${port}', flush=True)
while True:
    if (root / 'crash').exists():
        sys.exit(9)
    time.sleep(0.1)
`)
  const manager = new SidecarManager({
    python: fixturePython(),
    backendRoot: directory, staticDir: directory, pgBinDir: null, appConfigFile: '',
  }, directory, { onStateChange() {}, onLog() {} }, path.join(directory, 'backend.log'), port, false)
  return { manager, directory, port, async cleanup() {
    await manager.stop(2_000)
    fs.rmSync(directory, { recursive: true, force: true })
  } }
}

test('concurrent recovery waits for readiness and starts only one child', { timeout: 10_000 }, async () => {
  const f = await fixture()
  try {
    let settled = false
    const first = f.manager.recoverAfterExit({ VESTRY_DESKTOP_DEV: '1' })
    const second = f.manager.recoverAfterExit({ VESTRY_DESKTOP_DEV: '1' })
    const recovered = Promise.all([first, second])
    recovered.catch(() => {})
    first.then(() => { settled = true }, () => {})
    await delay(150)
    assert.equal(settled, false, 'recovery must not resolve while the backend is starting')
    fs.writeFileSync(path.join(f.directory, 'release'), '')
    await recovered
    assert.equal(f.manager.getStatus().state, 'ready')
    assert.equal(fs.readFileSync(path.join(f.directory, 'starts'), 'utf8'), 'start\n')
  } finally { await f.cleanup() }
})

test('initial attach refuses to stop a foreign listener', async () => {
  const f = await fixture()
  const server = http.createServer((_req, res) => res.end('{}'))
  try {
    await new Promise(resolve => server.listen(f.port, '127.0.0.1', resolve))
    await assert.rejects(f.manager.ensureReady({ VESTRY_DESKTOP_DEV: '1' }), /non-Vestry service/)
    assert.equal(server.listening, true)
    assert.equal(fs.existsSync(path.join(f.directory, 'starts')), false)
  } finally {
    await new Promise(resolve => server.close(resolve))
    await f.cleanup()
  }
})

test('failed recovery rejects and allows another recovery attempt', { timeout: 10_000 }, async () => {
  const f = await fixture()
  try {
    fs.writeFileSync(path.join(f.directory, 'fail'), '')
    fs.writeFileSync(path.join(f.directory, 'release'), '')
    await assert.rejects(f.manager.recoverAfterExit({ VESTRY_DESKTOP_DEV: '1' }), /exited unexpectedly/)
    fs.unlinkSync(path.join(f.directory, 'fail'))
    await f.manager.recoverAfterExit({ VESTRY_DESKTOP_DEV: '1' })
    assert.equal(f.manager.getStatus().state, 'ready')
  } finally { await f.cleanup() }
})

test('an already running child can crash and be recovered on the same port', { timeout: 10_000 }, async () => {
  const f = await fixture()
  try {
    fs.writeFileSync(path.join(f.directory, 'release'), '')
    f.manager.start({})
    await f.manager.waitUntilReady(3_000)
    const originalPid = f.manager.getStatus().pid
    fs.writeFileSync(path.join(f.directory, 'crash'), '')
    for (let attempt = 0; attempt < 100 && f.manager.getStatus().state !== 'failed'; attempt++) {
      await delay(20)
    }
    assert.equal(f.manager.getStatus().state, 'failed')
    assert.match(f.manager.getStatus().lastError, /code 9/)
    await assert.rejects(f.manager.waitUntilReady(30_000), /code 9/)
    assert.equal(f.manager.readyResolvers.length, 0)
    fs.unlinkSync(path.join(f.directory, 'crash'))
    await f.manager.recoverAfterExit({})
    assert.equal(f.manager.getStatus().state, 'ready')
    assert.equal(f.manager.getStatus().apiPort, f.port)
    assert.notEqual(f.manager.getStatus().pid, originalPid)
  } finally { await f.cleanup() }
})


test('aborted quit recovery preserves the owned live process and active work', async () => {
  const f = await fixture()
  try {
    fs.writeFileSync(path.join(f.directory, 'release'), '')
    await f.manager.ensureReady({ VESTRY_DESKTOP_DEV: '1' })
    const before = await f.manager.waitUntilReady()
    await f.manager.recoverAfterExit({ VESTRY_DESKTOP_DEV: '1' })
    assert.equal(f.manager.getStatus().pid, before.pid)
    assert.equal(fs.readFileSync(path.join(f.directory, 'starts'), 'utf8'), 'start\n')
  } finally { await f.cleanup() }
})

test('Unix-socket backend recovery preserves the Electron-owned TCP renderer host', { timeout: 20_000 }, async () => {
  const f = await fixture()
  const { SidecarManager } = require('./source-module.cjs')('sidecar')
  const host = http.createServer((_req, res) => res.end('renderer'))
  const manager = new SidecarManager(
    f.manager.paths, f.directory, { onStateChange() {}, onLog() {} },
    path.join(f.directory, 'socket-backend.log'), f.port, false,
    path.join(f.directory, 'backend.sock')
  )
  try {
    await new Promise(resolve => host.listen(f.port, '127.0.0.1', resolve))
    fs.writeFileSync(path.join(f.directory, 'release'), '')
    await manager.ensureReady({ VESTRY_DESKTOP_DEV: '1' })
    await manager.waitUntilReady(5000)
    await manager.stopGracefully(3000)
    await manager.recoverAfterExit({ VESTRY_DESKTOP_DEV: '1' })
    assert.equal(host.listening, true)
    assert.equal(await (await fetch(`http://127.0.0.1:${f.port}`)).text(), 'renderer')
    assert.equal(fs.readFileSync(path.join(f.directory, 'starts'), 'utf8'), 'start\nstart\n')
  } finally {
    await manager.stop(2000)
    await new Promise(resolve => host.close(resolve))
    await f.cleanup()
  }
})

test('update recovery readiness is bounded and Quit can reap a still-starting child', { timeout: 10_000 }, async () => {
  const f = await fixture()
  try {
    f.manager.start({})
    const before = f.manager.getStatus().pid
    await assert.rejects(f.manager.recoverAfterExit({}, 50), /did not become ready/)
    assert.equal(f.manager.getStatus().pid, before)
    await f.manager.stopGracefully(3000)
    assert.equal(f.manager.isProcessOwner(), false)
    await f.manager.stopGracefully(3000) // already stopped is idempotent
  } finally { await f.cleanup() }
})
