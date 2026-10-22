const assert = require('node:assert/strict')
const test = require('node:test')
const { RuntimeLifecycle } = require('./source-module.cjs')('runtime-lifecycle')

test('all quit intents share one drain and remaining budget; recovery is idempotent', async () => {
  const events = [], budgets = []; let resolve
  const life = new RuntimeLifecycle({ changed: v => events.push(v),
    prepare: async ms => { budgets.push(ms); await new Promise(r => { resolve = r }); return true },
    stop: async ms => { budgets.push(ms); events.push('stop') }, recover: async () => events.push('recover'),
  })
  const first = life.prepare(); assert.equal(first, life.prepare()); resolve(); await first
  await life.prepare(); assert.deepEqual(events, [true, 'stop']); assert.ok(budgets[1] <= budgets[0])
  await life.recover(); await life.recover(); assert.deepEqual(events, [true, 'stop', 'recover', false])
})

test('busy deadline resumes admission without killing backend', async () => {
  const events = []
  const life = new RuntimeLifecycle({ changed: v => events.push(v), prepare: async () => false,
    stop: async () => events.push('stop'), recover: async () => events.push('recover') }, 5)
  await assert.rejects(life.prepare(), /Active work/)
  assert.deepEqual(events, [true, 'recover', false])
})
