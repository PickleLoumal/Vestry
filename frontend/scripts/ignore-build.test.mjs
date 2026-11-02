import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync, spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const script = new URL('./ignore-build.mjs', import.meta.url)
test('website builds only for its inputs, and builds when history is unavailable', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-web-build-'))
  const git = (...args) => execFileSync('git', args, { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim()
  const write = name => { fs.mkdirSync(path.dirname(path.join(root, name)), { recursive: true }); fs.writeFileSync(path.join(root, name), 'changed') }
  const decide = (previous, current) => spawnSync(process.execPath, [fileURLToPath(script)], {
    cwd: path.join(root, 'frontend'), env: { ...process.env, VERCEL_GIT_PREVIOUS_SHA: previous, VERCEL_GIT_COMMIT_SHA: current },
  }).status
  try {
    git('init'); git('config', 'user.email', 'fixture@example.invalid'); git('config', 'user.name', 'Fixture')
    write('frontend/index.html'); git('add', '.'); git('commit', '-m', 'baseline')
    const base = git('rev-parse', 'HEAD')
    write('desktop/src/main.ts'); write('vestry/insights/worker.py'); write('.github/workflows/desktop-beta.yml')
    git('add', '.'); git('commit', '-m', 'desktop backend and CI only')
    assert.equal(decide(base, git('rev-parse', 'HEAD')), 0)
    for (const input of ['frontend/src/site.ts', 'packages/runtime-contracts/src/index.ts', 'packages/telemetry/sentry.ts', 'vestry/runtime/plugins/pdf/plugin.json', '.vercelignore']) {
      const before = git('rev-parse', 'HEAD'); write(input); git('add', '.'); git('commit', '-m', input)
      assert.equal(decide(before, git('rev-parse', 'HEAD')), 1, input)
    }
    assert.equal(decide('', ''), 1)
    assert.equal(decide('missing-commit', base), 1)
  } finally { fs.rmSync(root, { recursive: true, force: true }) }
})
