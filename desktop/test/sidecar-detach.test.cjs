const assert = require('node:assert/strict')
const { fork } = require('node:child_process')
const { once } = require('node:events')
const fs = require('node:fs')
const { stripTypeScriptTypes } = require('node:module')
const os = require('node:os')
const path = require('node:path')
const { setTimeout: delay } = require('node:timers/promises')

async function loadManager() {
  const source = fs.readFileSync(path.join(__dirname, '../src/sidecar.ts'), 'utf8')
  const javascript = stripTypeScriptTypes(source, { mode: 'transform' })
  return import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`)
}

if (process.argv[2] === 'host') {
  void (async () => {
    const { SidecarManager } = await loadManager()
    const directory = process.argv[3]
    const localPython = path.resolve(__dirname, '../../venv/bin/python')
    const manager = new SidecarManager(
      {
        python: process.env.VESTRY_TEST_PYTHON || (fs.existsSync(localPython) ? localPython : 'python3'),
        backendRoot: directory,
        staticDir: directory,
        pgBinDir: null,
        appConfigFile: '',
      },
      directory,
      { onStateChange() {}, onLog() {} },
      path.join(directory, 'backend.log'),
      18642
    )
    manager.start({ VESTRY_DESKTOP_DEV: '1' })
    const status = await manager.waitUntilReady(5_000)
    process.send({ pid: status.pid, apiPort: status.apiPort })
  })().catch((error) => {
    console.error(error)
    process.exit(1)
  })
} else {
  const test = require('node:test')

  test('detached backend can write startup and error logs after its Electron host exits', { timeout: 15_000 }, async () => {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-detach-'))
    const packageDirectory = path.join(directory, 'vestry/desktop')
    fs.mkdirSync(packageDirectory, { recursive: true })
    fs.writeFileSync(path.join(directory, 'vestry/__init__.py'), '')
    fs.writeFileSync(path.join(packageDirectory, '__init__.py'), '')
    // Readiness from a previous launch must not be replayed by the log reader.
    fs.writeFileSync(path.join(directory, 'backend.log'), 'VESTRY_DESKTOP_READY port=18641\n')
    fs.writeFileSync(path.join(packageDirectory, 'serve.py'), `
import os
from pathlib import Path
import sys
import time

root = Path.cwd()
print('VESTRY_DESKTOP_READY port=18642', flush=True)
deadline = time.monotonic() + 10
while not (root / 'release').exists():
    if time.monotonic() > deadline:
        os._exit(2)
    time.sleep(0.02)
try:
    print('VESTRY_DESKTOP_READY port=18642', flush=True)
    print('worker log after host exit', file=sys.stderr, flush=True)
    (root / 'result').write_text('ok')
except OSError as error:
    (root / 'result').write_text(type(error).__name__)
finally:
    os._exit(0)
`)
    const host = fork(__filename, ['host', directory], {
      stdio: ['ignore', 'pipe', 'pipe', 'ipc'],
      env: { ...process.env, VESTRY_DESKTOP_DETACH_SIDECAR: '1' },
    })
    let backendPid
    try {
      const [{ pid, apiPort }] = await once(host, 'message', { signal: AbortSignal.timeout(7_000) })
      backendPid = pid
      assert.equal(apiPort, 18642)
      const exited = once(host, 'exit')
      host.kill('SIGKILL')
      await exited
      fs.writeFileSync(path.join(directory, 'release'), '')
      for (let attempt = 0; attempt < 100 && !fs.existsSync(path.join(directory, 'result')); attempt++) {
        await delay(20)
      }
      assert.equal(fs.readFileSync(path.join(directory, 'result'), 'utf8'), 'ok')
      const log = fs.readFileSync(path.join(directory, 'backend.log'), 'utf8')
      assert.match(log, /worker log after host exit/)
      assert.equal(log.match(/VESTRY_DESKTOP_READY port=18642/g)?.length, 2)
    } finally {
      host.kill('SIGKILL')
      if (backendPid) {
        try { process.kill(-backendPid, 'SIGKILL') } catch {}
      }
      fs.rmSync(directory, { recursive: true, force: true })
    }
  })
}
