const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const devScript = fs.readFileSync(
  path.join(__dirname, '..', 'scripts', 'dev.sh'),
  'utf8',
)

test('desktop dev watcher is scoped to Electron source files', () => {
  assert.match(devScript, /npx tsup --watch src(?:\s|\\)/)
  assert.doesNotMatch(devScript, /npx tsup --watch --onSuccess/)
})

test('desktop dev launcher acquires runtime ownership before starting Vite', () => {
  const lockBoundary = devScript.indexOf('with-dev-runtime-lock.sh')
  const viteBoundary = devScript.indexOf('Starting Vite renderer')

  assert.notEqual(lockBoundary, -1)
  assert.notEqual(viteBoundary, -1)
  assert.ok(lockBoundary < viteBoundary)
})
