const { test } = require('node:test')
const assert = require('node:assert/strict')
const { mkdtempSync, rmSync } = require('node:fs')
const { tmpdir } = require('node:os')
const path = require('node:path')
const { spawn, spawnSync } = require('node:child_process')
const { createInterface } = require('node:readline')

test('bundled GenUI worker preserves the standalone JSONL protocol', async (t) => {
  const root = path.resolve(__dirname, '../..')
  const directory = mkdtempSync(path.join(tmpdir(), 'vestry-genui-worker-'))
  t.after(() => rmSync(directory, { recursive: true, force: true }))
  const worker = path.join(directory, 'worker.cjs')
  const build = spawnSync(path.join(root, 'frontend/node_modules/.bin/esbuild'), [
    path.join(root, 'frontend/scripts/genui-worker.mjs'),
    '--bundle', '--platform=node', '--format=cjs', '--target=node22',
    `--outfile=${worker}`,
  ], { encoding: 'utf8' })
  assert.equal(build.status, 0, build.stderr)

  await t.test('reports a disconnected owner and exits', () => {
    const result = spawnSync(process.execPath, [worker], {
      cwd: directory, input: '', encoding: 'utf8', timeout: 10000,
    })
    assert.equal(result.status, 1, result.stderr)
    assert.deepEqual(JSON.parse(result.stdout), {
      type: 'error', message: 'Composition owner disconnected',
    })
  })

  await t.test('exchanges evaluator messages and completes without installed dependencies', async () => {
    const child = spawn(process.execPath, [worker], { cwd: directory })
    const messages = []
    let stderr = ''
    child.stderr.on('data', (data) => { stderr += data })
    const lines = createInterface({ input: child.stdout })
    lines.on('line', (line) => {
      const message = JSON.parse(line)
      messages.push(message)
      if (message.type === 'evaluate') {
        child.stdin.write(`${JSON.stringify({ answers: { root: { choice: 'unavailable' } } })}\n`)
      }
      if (message.type === 'event' && message.event.type === 'complete') child.stdin.end()
    })
    const timeout = setTimeout(() => child.kill(), 10000)
    try {
      const exited = new Promise((resolve, reject) => {
        child.once('error', reject)
        child.once('close', (code) => resolve(code))
      })
      child.stdin.write(`${JSON.stringify({ prompt: 'Unavailable capability', candidates: [] })}\n`)
      assert.equal(await exited, 0, stderr)
      assert.equal(messages[0].type, 'evaluate')
      assert.ok(messages[0].questions.root.criteria.unavailable)
      assert.equal(messages.at(-1).event.type, 'complete')
      assert.equal(messages.at(-1).event.stopReason, 'unavailable')
    } finally {
      clearTimeout(timeout)
      lines.close()
      if (child.exitCode === null) child.kill()
    }
  })
})
