const assert = require('node:assert/strict')
const test = require('node:test')
const { EventEmitter } = require('node:events')
const { RuntimeLifecycle, bindQuitLifecycle } = require('./source-module.cjs')('runtime-lifecycle')
const flush = async () => { for (let n = 0; n < 8; n++) await new Promise(setImmediate) }
function fixture(overrides = {}) {
  const calls = []
  const life = new RuntimeLifecycle({ check: () => {},
    prepare: async () => calls.push('prepare'), stop: async () => calls.push('stop'),
    recover: async () => calls.push('recover'), forceStop: async () => calls.push('force'),
    warning: error => calls.push(error.message), ...overrides })
  return { life, calls }
}
function appFixture(life) {
  const app = new EventEmitter(), errors = []; let attempts = 0, exited = 0
  app.quit = () => { attempts++; const event = { prevented: false, preventDefault() { this.prevented = true } }; app.emit('before-quit', event); if (!event.prevented) exited++ }
  bindQuitLifecycle(app, life, async error => errors.push(error.message))
  return { app, errors, counts: () => ({ attempts, exited }) }
}
test('concurrent quit/update requests stop once and normal quit never recovers', async () => {
  let release
  const { life, calls } = fixture({ prepare: () => new Promise(resolve => { release = resolve }) })
  const first = life.shutdown('update'), second = life.shutdown('quit')
  assert.equal(first, second)
  await flush(); release(); await first
  await life.recover()
  assert.deepEqual(calls, ['stop']); assert.equal(life.phase, 'stopped')
})
test('bundle replacement cannot block ordinary quit, even when HTTP preparation fails', async () => {
  const { life, calls } = fixture({ prepare: async () => { throw Error('backend unavailable') },
    recover: async () => { throw Error('The application bundle changed; reopen Vestry to recover safely') } })
  const f = appFixture(life)
  f.app.quit(); f.app.quit(); await flush()
  assert.equal(f.counts().exited, 1); assert.deepEqual(f.errors, [])
  assert.deepEqual(calls, ['backend unavailable', 'stop'])
})
test('stop failure preserves original error and a second Quit retries without restarting', async () => {
  let stops = 0
  const { life, calls } = fixture({ stop: async () => { if (++stops === 1) throw Error('shutdown timeout') },
    recover: async () => { throw Error('bundle changed') } })
  const f = appFixture(life)
  f.app.quit(); await flush()
  assert.equal(life.phase, 'failed'); assert.equal(life.blocksWork, true)
  assert.deepEqual(f.errors, ['shutdown timeout'])
  f.app.quit(); await flush()
  assert.equal(stops, 2); assert.equal(f.counts().exited, 1)
  assert.equal(calls.includes('recover'), false)
})
test('data-operation veto leaves runtime running and allows later quit', async () => {
  let busy = true
  const { life, calls } = fixture({ check: () => { if (busy) throw Error('data operation') } })
  await assert.rejects(life.shutdown('quit'), /data operation/)
  assert.equal(life.phase, 'running'); assert.deepEqual(calls, [])
  busy = false; await life.shutdown('quit'); assert.equal(life.phase, 'stopped')
})
test('update recovery is explicit and idempotent; a rejected recovery cannot poison Quit', async () => {
  const { life, calls } = fixture({ recover: async () => { throw Error('bundle changed') } })
  await life.shutdown('update')
  await assert.rejects(life.recover(), /bundle changed/)
  assert.equal(life.phase, 'failed')
  const f = appFixture(life); f.app.quit(); await flush()
  assert.equal(f.counts().exited, 1); assert.deepEqual(f.errors, [])
  assert.deepEqual(calls, ['prepare', 'stop', 'prepare', 'stop'])
})
test('failed stop must not start update recovery', async () => {
  const { life, calls } = fixture({ stop: async () => { throw Error('still stopping') } })
  await assert.rejects(life.shutdown('update'), /still stopping/)
  await assert.rejects(life.recover(), /not stopped/)
  assert.equal(calls.includes('recover'), false)
})
test('successful update recovery can be followed by a new shutdown', async () => {
  const { life, calls } = fixture()
  await life.shutdown('update'); await life.recover(); await life.recover()
  assert.equal(life.phase, 'running'); assert.equal(life.blocksWork, false)
  await life.shutdown('quit')
  assert.deepEqual(calls, ['prepare', 'stop', 'recover', 'prepare', 'stop'])
})
test('quit during update recovery waits for that operation then stops the recovered runtime', async () => {
  let release
  const { life, calls } = fixture({ recover: () => new Promise(resolve => { release = resolve }) })
  await life.shutdown('update'); const recovery = life.recover(); await flush()
  const f = appFixture(life); f.app.quit(); f.app.quit(); await flush()
  assert.equal(f.counts().exited, 0)
  release(); await recovery; await flush()
  assert.equal(f.counts().exited, 1); assert.deepEqual(calls, ['prepare', 'stop', 'prepare', 'stop'])
})
test('explicit emergency stop remains available after a failed shutdown', async () => {
  const { life, calls } = fixture({ stop: async () => { throw Error('stuck') } })
  await assert.rejects(life.shutdown('quit'))
  await life.forceStop(); assert.equal(life.phase, 'stopped'); assert.equal(calls.at(-1), 'force')
})

test('a cancelled Quit veto cannot suppress recovery of a later update', async () => {
  let busy = true
  const { life, calls } = fixture({ check: () => { if (busy) throw Error('busy') } })
  await assert.rejects(life.shutdown('quit'))
  busy = false
  await life.shutdown('update'); await life.recover()
  assert.equal(life.phase, 'running'); assert.equal(calls.at(-1), 'recover')
})
test('telemetry failure cannot prevent an owned backend from stopping', async () => {
  const { life, calls } = fixture({ prepare: async () => { throw Error('HTTP failed') },
    warning: () => { throw Error('telemetry failed') } })
  await life.shutdown('quit'); assert.equal(life.phase, 'stopped'); assert.deepEqual(calls, ['stop'])
})

test('force quit cannot bypass an active restore and does not poison update recovery', async () => {
  let busy = true
  const { life, calls } = fixture({ check: () => { if (busy) throw Error('restore in progress') } })
  await assert.rejects(life.shutdown('quit'), /restore in progress/)
  await assert.rejects(life.forceStop(), /restore in progress/)
  assert.equal(life.phase, 'running'); assert.equal(life.blocksWork, false)
  assert.deepEqual(calls, [])
  busy = false
  await life.shutdown('update'); await life.recover()
  assert.equal(life.phase, 'running'); assert.equal(calls.at(-1), 'recover')
})

test('force quit rechecks data ownership after a failed stop and before the action', async () => {
  let busy = false
  const { life, calls } = fixture({ check: () => { if (busy) throw Error('restore in progress') },
    stop: async () => { throw Error('stop failed') } })
  await assert.rejects(life.shutdown('quit'), /stop failed/)
  busy = true // Restore started while the error dialog was open.
  await assert.rejects(life.forceStop(), /restore in progress/)
  assert.equal(life.phase, 'failed'); assert.equal(calls.includes('force'), false)
  busy = false; await life.forceStop()
  assert.equal(life.phase, 'stopped'); assert.equal(calls.at(-1), 'force')
})
