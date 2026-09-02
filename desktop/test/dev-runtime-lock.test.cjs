const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { once } = require('node:events')
const { spawn, spawnSync } = require('node:child_process')
const test = require('node:test')

const lockHelper = path.join(__dirname, '..', 'scripts', 'with-dev-runtime-lock.sh')

async function waitForFile(filePath, timeoutMs = 2_000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (fs.existsSync(filePath)) return
    await new Promise((resolve) => setTimeout(resolve, 20))
  }
  throw new Error(`Timed out waiting for ${filePath}`)
}

test('desktop dev runtime has one owner and recovers a stale owner', async (t) => {
  const temporaryHome = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-dev-lock-'))
  const lockDirectory = path.join(
    temporaryHome,
    'Application Support',
    'Vestry-Dev',
    'runtime.lock'
  )
  const ownerFile = path.join(lockDirectory, 'pid')
  t.after(() => fs.rmSync(temporaryHome, { recursive: true, force: true }))

  const first = spawn(
    'bash',
    [lockHelper, lockDirectory, process.execPath, '-e', 'setInterval(() => {}, 1_000)'],
    { stdio: ['ignore', 'pipe', 'pipe'] }
  )
  t.after(() => first.kill('SIGTERM'))
  await waitForFile(ownerFile)

  const duplicate = spawnSync(
    'bash',
    [lockHelper, lockDirectory, process.execPath, '-e', 'process.exit(0)'],
    { encoding: 'utf8' }
  )
  assert.notEqual(duplicate.status, 0)
  assert.match(duplicate.stderr, /desktop dev runtime is already running/i)

  first.kill('SIGTERM')
  await once(first, 'exit')

  fs.mkdirSync(lockDirectory)
  fs.writeFileSync(ownerFile, '999999\n')
  const recovered = spawnSync(
    'bash',
    [lockHelper, lockDirectory, process.execPath, '-e', 'process.exit(0)'],
    { encoding: 'utf8' }
  )
  assert.equal(recovered.status, 0, recovered.stderr)
  assert.equal(fs.existsSync(lockDirectory), false)
})
