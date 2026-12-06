const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

test('cold startup can outlast the idle window while actual migrations advance', async t => {
  const { waitForBaseline } = await import('../scripts/upgrade-readiness.mjs')
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-boot-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const logFile = path.join(dir, 'backend.log')
  const child = { exitCode: null, signalCode: null }
  // A busy runner can wake after its idle deadline with new revisions already on disk.
  let time = 0
  t.mock.method(performance, 'now', () => time)
  let checks = 0
  const ready = async () => {
    checks++
    time += 200
    fs.appendFileSync(logFile, `Running upgrade previous -> revision_${checks}, baseline\n`)
    return checks === 5 ? { desktop_build_id: '0.5.41' } : null
  }
  await waitForBaseline({ ready, version: '0.5.41', child, logFile, pollMs: 0, idleMs: 90 })
  assert.equal(checks, 5)
  await assert.rejects(waitForBaseline({
    version: '0.5.41', child, logFile, pollMs: 0, idleMs: 40,
    ready: async () => {
      time += 25
      fs.appendFileSync(logFile, 'Running upgrade previous -> revision_5, retry\n')
      return { desktop_build_id: '0.5.40' }
    },
  }), /last startup milestone: revision_5/)
})
