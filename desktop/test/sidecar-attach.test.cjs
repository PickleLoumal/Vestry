const assert = require('node:assert/strict')
const http = require('node:http')
const test = require('node:test')

const { SidecarManager, DEFAULT_API_PORT } = require('../dist/sidecar.js')

function makeManager() {
  return new SidecarManager(
    {
      python: process.execPath,
      backendRoot: process.cwd(),
      staticDir: process.cwd(),
      pgBinDir: null,
      appConfigFile: '',
    },
    process.cwd(),
    { onStateChange: () => {}, onLog: () => {} },
    require('node:path').join(require('node:os').tmpdir(), 'vestry-sidecar-test.log')
  )
}

test('tryAttach succeeds against a healthy local API', async () => {
  const server = http.createServer((_req, res) => {
    res.writeHead(200, { 'content-type': 'application/json' })
    res.end(
      JSON.stringify({
        status: 'ok',
        vestry_sidecar: true,
        desktop_sidecar_protocol: 2,
      })
    )
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const { port } = server.address()

  const manager = makeManager()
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

async function probe(url) {
  try {
    const response = await fetch(url)
    return response.ok
  } catch {
    return false
  }
}
