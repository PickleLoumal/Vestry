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
