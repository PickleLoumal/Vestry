const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { transformSync } = require('../../frontend/node_modules/esbuild')
const compiled = { exports: {} }
new Function('module', 'exports', 'require', transformSync(fs.readFileSync(path.join(__dirname, '../src/workspace-state.ts'), 'utf8'), { loader: 'ts', format: 'cjs' }).code)(compiled, compiled.exports, require)
const { readWorkspaceState, writeWorkspaceState, visibleBounds, restorableRoute } = compiled.exports

test('roundtrips workspace and handles corrupt or missing state', () => {
 const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-workspace-'))
 const file = path.join(dir, 'state.json')
 try {
  assert.deepEqual(readWorkspaceState(file), {})
  const state = { bounds: { x: 10, y: 20, width: 1200, height: 800 }, maximized: true, route: '/chat?session=abc', backgroundColor: '#141414' }
  writeWorkspaceState(file, state)
  assert.deepEqual(readWorkspaceState(file), state)
  fs.writeFileSync(file, '{')
  assert.deepEqual(readWorkspaceState(file), {})
 } finally { fs.rmSync(dir, { recursive: true }) }
})
test('restores working routes without replaying commands or auth callback tokens', () => {
 assert.equal(restorableRoute('/chat?new=1&session=abc&token=secret'), '/chat?session=abc')
 assert.equal(restorableRoute('/login?token=secret'), undefined)
 assert.equal(restorableRoute('/onboarding'), undefined)
 assert.equal(restorableRoute('/settings/appearance'), '/settings/appearance')
})
test('disconnected display resets placement; connected display constrains size', () => {
 const displays = [{ workArea: { x: 0, y: 25, width: 1440, height: 900 } }]
 assert.equal(visibleBounds({ x: 2000, y: 25, width: 1200, height: 800 }, displays), undefined)
 assert.deepEqual(visibleBounds({ x: 0, y: 25, width: 1800, height: 1000 }, displays), { x: 0, y: 25, width: 1440, height: 900 })
})
