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
} = require('./source-module.cjs')('sidecar')

function makeManager(preferredApiPort, backendRoot = process.cwd()) {
  return new SidecarManager(
    {
      python: process.env.VESTRY_TEST_PYTHON ?? path.resolve(__dirname, '..', '..', 'venv', 'bin', 'python'),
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
  assert.equal(environment.QWEN_VERIFY_SSL, 'true')
  assert.equal(
    Object.hasOwn(desktopRuntimeEnvironment(dataHome, {}), 'QWEN_VERIFY_SSL'),
    false
  )
  assert.equal(environment.VESTRY_DATA_HOME, dataHome)
  assert.equal(
    environment.VESTRY_ANALYSIS_WORKSPACE_ROOT,
    path.join(dataHome, 'analysis-workspaces')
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
    environment.VESTRY_ANALYSIS_WORKSPACE_ROOT,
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

test(
  'packaged lifecycle reaps independent analysis groups in the backend session',
  { skip: process.platform !== 'darwin' },
  async (t) => {
    const backendRoot = path.join(
      __dirname,
      'fixtures',
      'process-tree-runtime'
    )
    const python =
      process.env.VESTRY_TEST_PYTHON ??
      path.resolve(__dirname, '..', '..', 'venv', 'bin', 'python')
    if (!fs.existsSync(python)) {
      t.skip(`test Python is unavailable: ${python}`)
      return
    }
    const runtimeRoot = fs.mkdtempSync(
      path.join(os.tmpdir(), 'vestry-sidecar-session-')
    )
    const descendantPidFile = path.join(runtimeRoot, 'descendant.pid')

    const manager = new SidecarManager(
      {
        python,
        backendRoot,
        staticDir: runtimeRoot,
        pgBinDir: null,
        appConfigFile: '',
      },
      runtimeRoot,
      { onStateChange: () => {}, onLog: () => {} },
      path.join(runtimeRoot, 'sidecar.log'),
      await findAvailableLoopbackPort()
    )

    const descendantReadyFile = path.join(runtimeRoot, 'descendant.ready')
    const startRuntime = async () => {
      manager.start({
        VESTRY_DESKTOP_DEV: undefined,
        VESTRY_TEST_DESCENDANT_PID_FILE: descendantPidFile,
      })
      const status = await manager.waitUntilReady(2_000)
      const topology = JSON.parse(fs.readFileSync(descendantPidFile, 'utf8'))
      assert.equal(status.pid, topology.backend_pid)
      assert.equal(topology.backend_sid, topology.backend_pid)
      assert.equal(topology.descendant_sid, topology.backend_sid)
      assert.notEqual(topology.descendant_pgid, topology.backend_pgid)
      assert.equal(processExists(topology.descendant_pid), true)
      return topology
    }

    let topology = null
    try {
      topology = await startRuntime()

      process.kill(topology.backend_pid, 'SIGKILL')

      assert.equal(await waitForProcessExit(topology.backend_pid, 2_000), true)
      assert.equal(
        await waitForProcessExit(topology.descendant_pid, 5_000),
        true
      )
      assert.equal(await waitForProcessOwnershipRelease(manager, 1_000), true)

      fs.rmSync(descendantPidFile, { force: true })
      fs.rmSync(descendantReadyFile, { force: true })
      topology = await startRuntime()

      await manager.stop(200)

      assert.equal(await waitForProcessExit(topology.backend_pid, 2_000), true)
      assert.equal(await waitForProcessExit(topology.descendant_pid, 2_000), true)
    } finally {
      await manager.stop(0)
      if (topology?.backend_pid && processExists(topology.backend_pid)) {
        process.kill(topology.backend_pid, 'SIGKILL')
      }
      if (topology?.descendant_pid && processExists(topology.descendant_pid)) {
        process.kill(topology.descendant_pid, 'SIGKILL')
      }
      fs.rmSync(runtimeRoot, { recursive: true, force: true })
    }
  }
)

test(
  'packaged parent pipe shuts down the real analysis service when its Electron owner dies',
  { skip: process.platform !== 'darwin' },
  async (t) => {
    const python =
      process.env.VESTRY_TEST_PYTHON ??
      path.resolve(__dirname, '..', '..', 'venv', 'bin', 'python')
    if (!fs.existsSync(python)) {
      t.skip(`test Python is unavailable: ${python}`)
      return
    }
    const runtimeRoot = fs.mkdtempSync(
      path.join(os.tmpdir(), 'vestry-sidecar-parent-pipe-')
    )
    const manifestFile = path.join(runtimeRoot, 'runtime.json')
    const owner = spawn(
      process.execPath,
      [
        path.join(
          __dirname,
          'fixtures',
          'production-parent-pipe-owner.cjs'
        ),
      ],
      {
        env: {
          ...process.env,
          VESTRY_TEST_BACKEND_ROOT: path.resolve(__dirname, '..', '..'),
          VESTRY_TEST_MANIFEST: manifestFile,
          VESTRY_TEST_PYTHON: python,
          VESTRY_TEST_WORKSPACE_ROOT: path.join(
            runtimeRoot,
            'analysis-workspaces'
          ),
        },
        stdio: ['ignore', 'pipe', 'pipe'],
      }
    )

    let topology = null
    try {
      await waitForChildOutput(owner, 'VESTRY_TEST_PARENT_PIPE_READY', 10_000)
      topology = JSON.parse(fs.readFileSync(manifestFile, 'utf8'))
      assert.equal(topology.backend_ppid, owner.pid)
      assert.equal(topology.backend_sid, topology.backend_pid)
      assert.equal(topology.analysis_sid, topology.analysis_pid)
      assert.notEqual(topology.analysis_pgid, topology.backend_pgid)

      process.kill(owner.pid, 'SIGKILL')

      assert.equal(await waitForChildExit(owner, 2_000), true)
      assert.equal(await waitForProcessExit(topology.backend_pid, 5_000), true)
      assert.equal(await waitForProcessExit(topology.analysis_pid, 5_000), true)
    } finally {
      if (owner.exitCode === null && owner.signalCode === null) {
        owner.kill('SIGKILL')
      }
      if (topology?.backend_pid && processExists(topology.backend_pid)) {
        process.kill(topology.backend_pid, 'SIGKILL')
      }
      if (topology?.analysis_pid && processExists(topology.analysis_pid)) {
        process.kill(topology.analysis_pid, 'SIGKILL')
      }
      fs.rmSync(runtimeRoot, { recursive: true, force: true })
    }
  }
)

async function probe(url) {
  try {
    const response = await fetch(url)
    return response.ok
  } catch {
    return false
  }
}

function processExists(pid) {
  try {
    process.kill(pid, 0)
    return true
  } catch {
    return false
  }
}

async function waitForProcessExit(pid, timeoutMs) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (!processExists(pid)) return true
    await new Promise((resolve) => setTimeout(resolve, 25))
  }
  return !processExists(pid)
}

function waitForChildOutput(child, marker, timeoutMs) {
  return new Promise((resolve, reject) => {
    let stdout = ''
    let stderr = ''
    const finish = (error) => {
      clearTimeout(timer)
      child.stdout.off('data', onStdout)
      child.stderr.off('data', onStderr)
      child.off('error', onError)
      child.off('exit', onExit)
      if (error) reject(error)
      else resolve()
    }
    const onStdout = (chunk) => {
      stdout = `${stdout}${chunk.toString('utf8')}`.slice(-16 * 1024)
      if (stdout.includes(marker)) finish(null)
    }
    const onStderr = (chunk) => {
      stderr = `${stderr}${chunk.toString('utf8')}`.slice(-16 * 1024)
    }
    const onError = (error) => finish(error)
    const onExit = (code, signal) =>
      finish(
        new Error(
          `owner fixture exited before readiness (code=${code} signal=${signal}): ${stderr}`
        )
      )
    const timer = setTimeout(
      () => finish(new Error(`owner fixture did not emit ${marker}: ${stderr}`)),
      timeoutMs
    )
    child.stdout.on('data', onStdout)
    child.stderr.on('data', onStderr)
    child.once('error', onError)
    child.once('exit', onExit)
  })
}

function waitForChildExit(child, timeoutMs) {
  if (child.exitCode !== null || child.signalCode !== null) {
    return Promise.resolve(true)
  }
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      child.off('exit', onExit)
      resolve(false)
    }, timeoutMs)
    const onExit = () => {
      clearTimeout(timer)
      resolve(true)
    }
    child.once('exit', onExit)
  })
}

async function waitForProcessOwnershipRelease(manager, timeoutMs) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (!manager.isProcessOwner()) return true
    await new Promise((resolve) => setTimeout(resolve, 25))
  }
  return !manager.isProcessOwner()
}
