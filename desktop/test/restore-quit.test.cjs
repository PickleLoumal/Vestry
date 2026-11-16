const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { setTimeout: delay } = require('node:timers/promises')
const fixturePython = require('./fixture-python.cjs')
const { SidecarManager, findAvailableLoopbackPort } = require('./source-module.cjs')('sidecar')
const { RuntimeLifecycle } = require('./source-module.cjs')('runtime-lifecycle')

for (const rollback of [false, true]) test(`quit after restore helper settles while READY never arrives (rollback=${rollback})`, { timeout: 10_000 }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-restore-quit-'))
  const port = await findAvailableLoopbackPort()
  fs.mkdirSync(path.join(dir, 'vestry/desktop'), { recursive: true })
  for (const file of ['vestry/__init__.py', 'vestry/desktop/__init__.py']) fs.writeFileSync(path.join(dir, file), '')
  fs.writeFileSync(path.join(dir, 'vestry/desktop/serve.py'), `
import time
from pathlib import Path
if not Path('started').exists():
    Path('started').touch()
    print('VESTRY_DESKTOP_READY port=${port}', flush=True)
while True: time.sleep(.01)
`)
  const manager = new SidecarManager({ python: fixturePython(), backendRoot: dir,
    staticDir: dir, pgBinDir: null, appConfigFile: '' }, dir,
    { onStateChange() {}, onLog() {} }, path.join(dir, 'backend.log'), port, false)
  const lifecycle = new RuntimeLifecycle({
    check() { if (manager.isDataOperationActive()) throw new Error('Data operation active') },
    prepare: async () => {}, stop: ms => manager.stopGracefully(ms),
    forceStop: () => manager.stop(500), recover: async () => {}, warning() {},
  }, 2000)
  let releaseHelper
  let helperStarted = false
  let stage = ''
  let restoring
  manager.runBackupHelper = async () => {
    helperStarted = true
    await new Promise(resolve => { releaseHelper = resolve })
    if (rollback) throw new Error('Restore failed; rollback completed')
    return { ok: true }
  }
  try {
    manager.start({})
    await manager.waitUntilReady(3000)
    restoring = manager.restoreEncryptedBackup('synthetic', 'synthetic', '0.0.0', {}, value => { stage = value })
      .then(() => null, error => error)
    for (let attempt = 0; attempt < 100 && !helperStarted; attempt++) await delay(10)
    assert.equal(helperStarted, true)
    await assert.rejects(lifecycle.shutdown('quit'), /Data operation active/)
    await assert.rejects(lifecycle.forceStop(), /Data operation active/)
    releaseHelper()
    for (let attempt = 0; attempt < 100 && stage !== 'restarting'; attempt++) await delay(10)
    assert.equal(stage, 'restarting')
    assert.equal(manager.isDataOperationActive(), false)
    assert.equal(manager.getStatus().state, 'starting')
    await lifecycle.shutdown('quit')
    assert.equal(lifecycle.phase, 'stopped')
    assert.ok(await restoring instanceof Error)
    assert.equal(manager.readyResolvers.length, 0)
  } finally {
    releaseHelper?.()
    await manager.stop(1000)
    if (restoring) await restoring
    fs.rmSync(dir, { recursive: true, force: true })
  }
})
