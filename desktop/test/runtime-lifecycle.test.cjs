const assert = require('node:assert/strict')
const test = require('node:test')
const { EventEmitter } = require('node:events')
const { RuntimeLifecycle, bindQuitLifecycle } = require('./source-module.cjs')('runtime-lifecycle')
const flush = async () => { for (let n = 0; n < 8; n++) await new Promise(setImmediate) }
function fixture(overrides = {}) {
  const calls = []
  const life = new RuntimeLifecycle({ check: () => {},
    stop: async () => calls.push('stop'), forceStop: async () => calls.push('force'),
    ...overrides })
  return { life, calls }
}
function appFixture(life) {
  const app = new EventEmitter(), errors = []; let attempts = 0, exited = 0
  app.quit = () => { attempts++; const event = { prevented: false, preventDefault() { this.prevented = true } }; app.emit('before-quit', event); if (!event.prevented) exited++ }
  bindQuitLifecycle(app, life, async error => errors.push(error.message))
  return { app, errors, counts: () => ({ attempts, exited }) }
}
test('concurrent quit requests join the same stop', async () => {
  let release, stops = 0
  const { life } = fixture({ stop: () => { stops++; return new Promise(resolve => { release = resolve }) } })
  const first = life.shutdown()
  assert.equal(life.shutdown(), first)
  release()
  await first
  assert.equal(stops, 1)
  assert.equal(life.phase, 'stopped')
})
test('stop failure preserves original error and a second Quit retries without restarting', async () => {
  let stops = 0
  const { life, calls } = fixture({ stop: async () => { if (++stops === 1) throw Error('shutdown timeout') } })
  const f = appFixture(life)
  f.app.quit(); await flush()
  assert.equal(life.phase, 'failed'); assert.equal(life.blocksWork, true)
  assert.deepEqual(f.errors, ['shutdown timeout'])
  f.app.quit(); await flush()
  assert.equal(stops, 2); assert.equal(f.counts().exited, 1)
})
test('data-operation veto leaves runtime running and allows later quit', async () => {
  let busy = true
  const { life, calls } = fixture({ check: () => { if (busy) throw Error('data operation') } })
  await assert.rejects(life.shutdown(), /data operation/)
  assert.equal(life.phase, 'running'); assert.deepEqual(calls, [])
  busy = false; await life.shutdown(); assert.equal(life.phase, 'stopped')
})
test('explicit emergency stop remains available after a failed shutdown', async () => {
  const { life, calls } = fixture({ stop: async () => { throw Error('stuck') } })
  await assert.rejects(life.shutdown())
  await life.forceStop(); assert.equal(life.phase, 'stopped'); assert.equal(calls.at(-1), 'force')
})

test('force quit cannot bypass an active restore', async () => {
  let busy = true
  const { life, calls } = fixture({ check: () => { if (busy) throw Error('restore in progress') } })
  await assert.rejects(life.shutdown(), /restore in progress/)
  await assert.rejects(life.forceStop(), /restore in progress/)
  assert.equal(life.phase, 'running'); assert.equal(life.blocksWork, false)
  assert.deepEqual(calls, [])
  busy = false
  await life.shutdown()
  assert.equal(life.phase, 'stopped'); assert.equal(calls.at(-1), 'stop')
})

test('force quit rechecks data ownership after a failed stop and before the action', async () => {
  let busy = false
  const { life, calls } = fixture({ check: () => { if (busy) throw Error('restore in progress') },
    stop: async () => { throw Error('stop failed') } })
  await assert.rejects(life.shutdown(), /stop failed/)
  busy = true // Restore started while the error dialog was open.
  await assert.rejects(life.forceStop(), /restore in progress/)
  assert.equal(life.phase, 'failed'); assert.equal(calls.includes('force'), false)
  busy = false; await life.forceStop()
  assert.equal(life.phase, 'stopped'); assert.equal(calls.at(-1), 'force')
})
