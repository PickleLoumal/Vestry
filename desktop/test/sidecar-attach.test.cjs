const assert = require('node:assert/strict')
const fs = require('node:fs')
const http = require('node:http')
const os = require('node:os')
const path = require('node:path')
const { spawn } = require('node:child_process')
const test = require('node:test')

const {
  SidecarManager,
  DEFAULT_API_PORT,
  desktopRuntimeEnvironment,
  findAvailableLoopbackPort,
} = require('../dist/sidecar.js')

function makeManager(preferredApiPort, backendRoot = process.cwd()) {
  return new SidecarManager(
    {
      python: process.execPath,
      backendRoot,
      staticDir: process.cwd(),
      pgBinDir: null,
      appConfigFile: '',
    },
    process.cwd(),
    { onStateChange: () => {}, onLog: () => {} },
    require('node:path').join(require('node:os').tmpdir(), 'vestry-sidecar-test.log'),
    preferredApiPort
  )
}

test('tryAttach succeeds against a healthy local API', async () => {
  const server = http.createServer((_req, res) => {
    res.writeHead(200, { 'content-type': 'application/json' })
    res.end(
      JSON.stringify({
        status: 'ok',
        vestry_sidecar: true,
        desktop_sidecar_protocol: 3,
      })
    )
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const { port } = server.address()

  // Packaged builds do not ship the development OpenAPI artifact, so protocol
  // compatibility alone is the expected attach contract in this fixture.
  const manager = makeManager(undefined, os.tmpdir())
  try {
    assert.equal(await manager.tryAttach(port), true)
    const status = manager.getStatus()
    assert.equal(status.state, 'ready')
    assert.equal(status.apiPort, port)
    assert.equal(manager.isProcessOwner(), false)
    // Attached sidecars must not be killed on stop — Electron restarts reuse them.
    await manager.stop()
    assert.equal(manager.getStatus().state, 'stopped')
    assert.equal(await probe(`http://127.0.0.1:${port}/health`), true)
  } finally {
    await new Promise((resolve) => server.close(resolve))
  }
})

test('tryAttach fails when nothing listens', async () => {
  const manager = makeManager()
  assert.equal(await manager.tryAttach(1), false)
  assert.equal(manager.getStatus().state, 'stopped')
})

test('DEFAULT_API_PORT stays on the Vite proxy contract', () => {
  assert.equal(DEFAULT_API_PORT, 8642)
})

test('desktop runtime keeps writable data and caches under dataHome', () => {
  const dataHome = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-runtime-env-'))
  const environment = desktopRuntimeEnvironment(dataHome, {
    PRESERVED_VALUE: 'yes',
    QWEN_VERIFY_SSL: 'true',
  })

  assert.equal(environment.PRESERVED_VALUE, 'yes')
  assert.equal(environment.QWEN_VERIFY_SSL, 'false')
  assert.equal(environment.VESTRY_DATA_HOME, dataHome)
  assert.equal(
    environment.VESTRY_SCOUT_MEMORY_ROOT,
    path.join(dataHome, 'scout-memory')
  )
  assert.equal(
    environment.MPLCONFIGDIR,
    path.join(dataHome, 'cache', 'matplotlib')
  )
  assert.equal(environment.MPLBACKEND, 'Agg')
  assert.equal(
    environment.PYTHONPYCACHEPREFIX,
    path.join(dataHome, 'cache', 'pycache')
  )
  assert.equal(
    environment.XDG_CACHE_HOME,
    path.join(dataHome, 'cache', 'xdg')
  )

  for (const directory of [
    environment.VESTRY_SCOUT_MEMORY_ROOT,
    environment.MPLCONFIGDIR,
    environment.PYTHONPYCACHEPREFIX,
    environment.XDG_CACHE_HOME,
  ]) {
    assert.equal(fs.statSync(directory).isDirectory(), true)
  }
})

test('findAvailableLoopbackPort returns a bindable ephemeral port', async () => {
  const port = await findAvailableLoopbackPort()
  const server = require('node:net').createServer()
  try {
    await new Promise((resolve, reject) => {
      server.once('error', reject)
      server.listen(port, '127.0.0.1', resolve)
    })
  } finally {
    await new Promise((resolve) => server.close(resolve))
  }
})

test('ensureReady never terminates an unidentified local listener', async () => {
  const net = require('node:net')
  const server = net.createServer((socket) => {
    socket.once('data', () => socket.destroy())
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const { port } = server.address()
  const manager = makeManager(port)

  try {
    await assert.rejects(
      manager.ensureReady({}),
      new RegExp(`Port ${port} is occupied by a non-Vestry service`)
    )
    assert.equal(server.listening, true)
  } finally {
    await new Promise((resolve) => server.close(resolve))
  }
})

test('ensureReady replaces an unresponsive Vestry sidecar left by a prior desktop run', async () => {
  const port = await findAvailableLoopbackPort()
  const fixture = path.join(__dirname, 'fixtures', 'hung-vestry-sidecar.cjs')
  const staleSidecar = spawn(
    process.execPath,
    [
      fixture,
      '-m',
      'vestry.desktop.serve',
      '--home',
      process.cwd(),
      '--port',
      String(port),
    ],
    {
      cwd: process.cwd(),
      stdio: ['ignore', 'pipe', 'inherit'],
    }
  )
  await new Promise((resolve, reject) => {
    staleSidecar.once('error', reject)
    staleSidecar.stdout.once('data', resolve)
  })
  const manager = makeManager(port)

  try {
    await manager.ensureReady({})
    await new Promise((resolve, reject) => {
      if (staleSidecar.exitCode !== null || staleSidecar.signalCode !== null) {
        resolve()
        return
      }
      const timer = setTimeout(
        () => reject(new Error('stale Vestry sidecar was not terminated')),
        2_000
      )
      staleSidecar.once('exit', () => {
        clearTimeout(timer)
        resolve()
      })
    })
    assert.equal(await probe(`http://127.0.0.1:${port}/health`), false)
  } finally {
    staleSidecar.kill('SIGKILL')
    await manager.stop()
  }
})

async function probe(url) {
  try {
    const response = await fetch(url)
    return response.ok
  } catch {
    return false
  }
}
