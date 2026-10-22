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

test('shutdown timeout permits retry while the original launcher finishes; no replacement starts', { timeout: 10_000 }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-slow-exit-'))
  const port = await findAvailableLoopbackPort()
  const pkg = path.join(dir, 'vestry/desktop'); fs.mkdirSync(pkg, { recursive: true })
  fs.writeFileSync(path.join(dir, 'vestry/__init__.py'), '')
  fs.writeFileSync(path.join(pkg, '__init__.py'), '')
  fs.writeFileSync(path.join(pkg, 'serve.py'), `
import signal, time
from pathlib import Path
Path('starts').write_text('one')
def stop(*args):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(.3)
    Path('closed').touch()
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
print('VESTRY_DESKTOP_READY port=${port}', flush=True)
while True: time.sleep(.01)
`)
  const manager = new SidecarManager({ python: fixturePython(), backendRoot: dir,
    staticDir: dir, pgBinDir: null, appConfigFile: '' }, dir,
    { onStateChange() {}, onLog() {} }, path.join(dir, 'log'), port, false)
  try {
    manager.start({}); await manager.waitUntilReady(3000)
    await assert.rejects(manager.stopGracefully(20), /did not finish/)
    await assert.rejects(manager.recoverAfterExit({}, 100), /still completing/)
    await manager.stopGracefully(3000)
    assert.equal(fs.existsSync(path.join(dir, 'closed')), true)
    assert.equal(fs.readFileSync(path.join(dir, 'starts'), 'utf8'), 'one')
    assert.equal(manager.isProcessOwner(), false)
  } finally { await manager.stop(1000); fs.rmSync(dir, { recursive: true, force: true }) }
})

test('explicit emergency quit reaps an unresponsive owned runtime after graceful timeout', { timeout: 10_000 }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-unresponsive-exit-'))
  const port = await findAvailableLoopbackPort()
  const pkg = path.join(dir, 'vestry/desktop'); fs.mkdirSync(pkg, { recursive: true })
  fs.writeFileSync(path.join(dir, 'vestry/__init__.py'), '')
  fs.writeFileSync(path.join(pkg, '__init__.py'), '')
  fs.writeFileSync(path.join(pkg, 'serve.py'), `
import signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
print('VESTRY_DESKTOP_READY port=${port}', flush=True)
while True: time.sleep(.01)
`)
  const manager = new SidecarManager({ python: fixturePython(), backendRoot: dir,
    staticDir: dir, pgBinDir: null, appConfigFile: '' }, dir,
    { onStateChange() {}, onLog() {} }, path.join(dir, 'log'), port, false)
  try {
    manager.start({}); await manager.waitUntilReady(3000)
    const pid = manager.getStatus().pid
    await assert.rejects(manager.stopGracefully(20), /did not finish/)
    await manager.stop(30)
    assert.throws(() => process.kill(pid, 0), error => error.code === 'ESRCH')
    assert.equal(manager.isProcessOwner(), false)
  } finally { await manager.stop(1000); fs.rmSync(dir, { recursive: true, force: true }) }
})
