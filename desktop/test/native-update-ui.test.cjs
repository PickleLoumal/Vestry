const assert = require('node:assert/strict')
const test = require('node:test')
const { EventEmitter } = require('node:events')
const { PassThrough } = require('node:stream')
const load = require('./source-module.cjs')

test('native presentation is lazy, preserves framed actions, and can reopen after helper failure', () => {
  const processes = [], actions = [], errors = []
  const { createNativeUpdateUI, parseUpdateUIAction } = load('native-update-ui', {
    'node:child_process': { spawn(executable, args) {
      assert.equal(executable, '/native/update-ui')
      assert.deepEqual(args, ['/Applications/Vestry.app'])
      const child = new EventEmitter()
      child.stdin = new PassThrough(); child.stdout = new PassThrough(); child.stderr = new PassThrough()
      child.kill = () => child.emit('close', 0)
      processes.push(child)
      return child
    } },
  })
  const ui = createNativeUpdateUI('/native/update-ui', '/Applications/Vestry.app', action => actions.push(action), error => errors.push(error))
  const model = { state: { phase: 'available', version: '1.2.0' }, currentVersion: '1.0.0', releaseNotes: '## Notes\n中文', autoDownload: true }
  ui.render(model)
  assert.equal(processes.length, 0)
  ui.render(model, 'foreground')
  assert.deepEqual(JSON.parse(processes[0].stdin.read().toString()), { command: 'render', ...model, show: 'foreground' })
  processes[0].stdout.write('{"action":"down')
  assert.equal(actions.length, 0)
  processes[0].stdout.write('load"}\n{"action":"autoDownload","value":false}\n')
  assert.deepEqual(actions, [{ action: 'download' }, { action: 'autoDownload', value: false }])
  ui.hide()
  assert.equal(JSON.parse(processes[0].stdin.read().toString()).command, 'hide')
  processes[0].emit('error', new Error('helper failed'))
  processes[0].emit('close', 1)
  assert.equal(errors.length, 1)
  ui.render(model, 'foreground')
  assert.equal(processes.length, 2)
  ui.dispose()
  assert.equal(errors.length, 1)
  assert.equal(parseUpdateUIAction('{"action":"autoDownload","value":"false"}'), null)
  assert.equal(parseUpdateUIAction('{"action":"exec"}'), null)
})
