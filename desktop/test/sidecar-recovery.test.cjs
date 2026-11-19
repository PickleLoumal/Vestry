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

test('quit during startup probes prevents a late child spawn', async () => {
  const f = await fixture()
  try {
    const controller = new AbortController()
    const ready = f.manager.ensureReady({}, controller.signal)
    controller.abort()
    await f.manager.stopGracefully(1000)
    await assert.rejects(ready, { name: 'AbortError' })
    assert.equal(f.manager.isProcessOwner(), false)
    assert.equal(fs.existsSync(path.join(f.directory, 'starts')), false)
  } finally { await f.cleanup() }
})
