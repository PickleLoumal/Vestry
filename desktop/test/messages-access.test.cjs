const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { PassThrough } = require('node:stream')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { test } = require('node:test')
const ts = require('typescript')

function fixture() {
  const children = []
  const events = []
  const exports = {}
  const code = ts.transpileModule(readFileSync(path.join(__dirname, '../src/messages-access.ts'), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  vm.runInNewContext(code, { exports, require(name) {
    if (name === 'electron') return { app: { getPath: () => '/Applications/Vestry.app/Contents/MacOS/Vestry' } }
    if (name === 'node:child_process') return { spawn() {
      const child = new EventEmitter()
      child.stdout = new PassThrough()
      child.stderr = new PassThrough()
      child.kill = () => { child.killed = true }
      children.push(child)
      return child
    } }
    return require(name)
  } })
  return { children, events, guide: new exports.MessagesAccessGuide('/guide.js',
    () => events.push('granted'), () => events.push('closed'), error => events.push(error.message)) }
}

test('Allow releases when the guide is shown, and permission completion refreshes the app', async () => {
  const { guide, children, events } = fixture()
  const opening = guide.open()
  children[0].stdout.write('ready\n')
  await opening
  assert.deepEqual(events, [])
  children[0].stdout.write('granted\n')
  children[0].emit('close', 0, null)
  assert.deepEqual(events, ['granted', 'closed'])
})

test('a failed native startup rejects Allow instead of leaving it busy', async () => {
  const { guide, children } = fixture()
  const opening = guide.open()
  children[0].stderr.write('Invalid Objective-C selector')
  children[0].emit('close', 1, null)
  await assert.rejects(opening, /Invalid Objective-C selector/)
})

test('native errors after presentation reach the settings dialog', async () => {
  const { guide, children, events } = fixture()
  const opening = guide.open()
  children[0].stdout.write('ready\n')
  await opening
  children[0].stderr.write('Native callback failed')
  children[0].stdout.write('failed\n')
  children[0].emit('close', 0, null)
  assert.deepEqual(events, ['Native callback failed'])
})

test('reopening replaces the old guide without returning focus or reporting a false grant', async () => {
  const { guide, children, events } = fixture()
  const first = guide.open()
  children[0].stdout.write('ready\n')
  await first
  const second = guide.open()
  assert.equal(children[0].killed, true)
  children[0].emit('close', null, 'SIGTERM')
  children[1].stdout.write('ready\n')
  await second
  assert.deepEqual(events, [])
  children[1].stdout.write('cancelled\n')
  children[1].emit('close', 0, null)
  assert.deepEqual(events, ['closed'])
})
