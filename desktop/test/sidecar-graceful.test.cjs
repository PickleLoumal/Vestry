const assert = require('node:assert/strict'), test = require('node:test')
const fs = require('node:fs'), os = require('node:os'), path = require('node:path')
const childProcess = require('node:child_process')
const fixturePython = require('./fixture-python.cjs')
const sessionProbes = []
const { SidecarManager, findAvailableLoopbackPort } = require('./source-module.cjs')('sidecar', {
  'node:child_process': {
    ...childProcess,
    spawn(command, args, options) {
      if (args?.includes('-I')) sessionProbes.push(args)
      return childProcess.spawn(command, args, options)
    },
  },
})
test('graceful exit signals launcher before its database child, with no group-wide termination', { timeout: 15000 }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-graceful-'))
  const port = await findAvailableLoopbackPort()
  const pkg = path.join(dir, 'vestry/desktop'); fs.mkdirSync(pkg, { recursive: true })
  fs.writeFileSync(path.join(dir, 'vestry/__init__.py'), '')
  fs.writeFileSync(path.join(pkg, '__init__.py'), '')
  fs.writeFileSync(path.join(pkg, 'serve.py'), `
import signal, subprocess, sys, time
from pathlib import Path
log = Path.cwd() / 'order'
db = subprocess.Popen([sys.executable, '-c', '''
import signal, time
from pathlib import Path
log=Path.cwd()/'order'
def stop(*args):
    with log.open('a') as f: f.write('database\\\\n')
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
Path('db-ready').touch()
while True: time.sleep(.01)
'''])
while not Path('db-ready').exists(): time.sleep(.01)
def stop(*args):
    with log.open('a') as f: f.write('services\\n')
    time.sleep(.1)
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
print('VESTRY_DESKTOP_READY port=${port}', flush=True)
try:
    while True: time.sleep(.01)
finally:
    db.terminate()
    db.wait(timeout=3)
`)
  const manager = new SidecarManager({ python: fixturePython(), backendRoot: dir,
    staticDir: dir, pgBinDir: null, appConfigFile: '' }, dir, { onStateChange() {}, onLog() {} }, path.join(dir, 'log'), port, false)
  try {
    await manager.ensureReady({})
    await manager.waitUntilReady()
    await manager.stopGracefully(5000)
    assert.deepEqual(fs.readFileSync(path.join(dir, 'order'), 'utf8').trim().split('\n'), ['services', 'database'])
    assert.equal(manager.isProcessOwner(), false)
    if (process.platform === 'darwin') {
      assert.ok(sessionProbes.length > 0, 'graceful shutdown must check the owned session')
      assert.ok(sessionProbes.every(args => args.includes('-B')),
        'isolated Python probes must not write bytecode into the signed bundle')
    }
  } finally { await manager.stop(1000); fs.rmSync(dir, { recursive: true, force: true }) }
})
