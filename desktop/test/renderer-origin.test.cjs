const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const http = require('node:http')
const { stripTypeScriptTypes } = require('node:module')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')

async function loadRuntime() {
  const source = fs.readFileSync(path.join(__dirname, '../src/sidecar.ts'), 'utf8')
  const javascript = stripTypeScriptTypes(source, { mode: 'transform' })
  return import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`)
}

function fixture(t) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-origin-'))
  t.after(() => fs.rmSync(home, { recursive: true, force: true }))
  return { home, log: path.join(home, 'backend.log') }
}

test('packaged restarts reuse one renderer origin even if the port is occupied', async (t) => {
  const { resolvePackagedApiPort } = await loadRuntime()
  const { home, log } = fixture(t)
  const first = await resolvePackagedApiPort(home, log)
  const server = http.createServer()
  await new Promise((resolve) => server.listen(first, '127.0.0.1', resolve))
  try {
    assert.equal(await resolvePackagedApiPort(home, log), first)
    fs.writeFileSync(log, 'VESTRY_DESKTOP_READY port=49999\n')
    assert.equal(await resolvePackagedApiPort(home, log), first)
  } finally {
    await new Promise((resolve) => server.close(resolve))
  }
})

test('upgrade adopts the last successful origin before persisting its endpoint', async (t) => {
  const { resolvePackagedApiPort } = await loadRuntime()
  const { home, log } = fixture(t)
  fs.writeFileSync(log, [
    'VESTRY_DESKTOP_PG_READY port=5842',
    'VESTRY_DESKTOP_READY port=49151',
    'VESTRY_DESKTOP_READY port=49152',
    'request body: VESTRY_DESKTOP_READY port=49153',
    'VESTRY_DESKTOP_READY port=99999',
    'VESTRY_DESKTOP_READY port=8642',
    '--- sidecar start (failed before ready) ---',
  ].join('\n'))
  assert.equal(await resolvePackagedApiPort(home, log), 49152)
  fs.unlinkSync(log)
  assert.equal(await resolvePackagedApiPort(home, log), 49152)
})

test('invalid saved endpoints fail visibly instead of silently changing origin', async (t) => {
  const { resolvePackagedApiPort } = await loadRuntime()
  const { home, log } = fixture(t)
  fs.writeFileSync(path.join(home, 'renderer-origin.json'), '{"apiPort":0}')
  await assert.rejects(resolvePackagedApiPort(home, log), /Invalid saved renderer port/)
})

test('packaged startup refuses a compatible backend belonging to another installation', async (t) => {
  const { resolvePackagedApiPort, SidecarManager } = await loadRuntime()
  const { home, log } = fixture(t)
  const port = await resolvePackagedApiPort(home, log)
  const server = http.createServer((_req, res) => {
    res.writeHead(200, { 'content-type': 'application/json' })
    res.end(JSON.stringify({ status: 'ok', vestry_sidecar: true, desktop_sidecar_protocol: 3 }))
  })
  await new Promise((resolve) => server.listen(port, '127.0.0.1', resolve))
  const manager = new SidecarManager(
    { python: process.execPath, backendRoot: home, staticDir: home, pgBinDir: null, appConfigFile: '' },
    home, { onStateChange() {}, onLog() {} }, log, port, false
  )
  try {
    await assert.rejects(manager.ensureReady({}), /occupied/)
    assert.equal(manager.getStatus().state, 'stopped')
    assert.equal(server.listening, true)
    assert.equal(await resolvePackagedApiPort(home, log), port)
  } finally {
    await new Promise((resolve) => server.close(resolve))
  }
})

test('packaged startup replaces its own stale process at the saved address', { timeout: 10000 }, async (t) => {
  const { resolvePackagedApiPort, SidecarManager } = await loadRuntime()
  const { home, log } = fixture(t)
  const port = await resolvePackagedApiPort(home, log)
  const stale = spawn(process.execPath, [
    path.join(__dirname, 'fixtures/hung-vestry-sidecar.cjs'),
    '-m', 'vestry.desktop.serve', '--home', home, '--port', String(port),
  ], { stdio: ['ignore', 'pipe', 'inherit'] })
  await new Promise((resolve, reject) => {
    stale.once('error', reject)
    stale.stdout.once('data', resolve)
  })
  const manager = new SidecarManager(
    { python: process.execPath, backendRoot: home, staticDir: home, pgBinDir: null, appConfigFile: '' },
    home, { onStateChange() {}, onLog() {} }, log, port, false
  )
  let restartedPort = null
  manager.start = () => { restartedPort = manager.preferredApiPort() }
  try {
    await manager.ensureReady({})
    assert.equal(restartedPort, port)
    assert.equal(stale.exitCode !== null || stale.signalCode !== null, true)
    assert.equal(await resolvePackagedApiPort(home, log), port)
  } finally {
    stale.kill('SIGKILL')
  }
})
