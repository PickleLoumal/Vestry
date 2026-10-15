const assert = require('node:assert/strict')
const test = require('node:test')
const { EventEmitter } = require('node:events')
const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { transformSync } = require('../../frontend/node_modules/esbuild')

function fixture() {
  let clock = 0
  let allowed = true
  const timers = new Map()
  const compiled = { exports: {} }
  const source = readFileSync(join(__dirname, '../src/renderer-recovery.ts'), 'utf8')
  new Function('module', 'exports', 'setTimeout', 'clearTimeout', transformSync(source, { loader: 'ts', format: 'cjs' }).code)(
    compiled, compiled.exports,
    (fn, delay) => { const id = {}; timers.set(id, { fn, delay }); return id },
    (id) => timers.delete(id)
  )
  const contents = new EventEmitter()
  contents.isDestroyed = () => false
  let reloads = 0
  contents.reload = () => { reloads += 1 }
  const dispose = compiled.exports.installRendererRecovery(contents, {
    now: () => clock,
    canReload: () => allowed,
    report: () => { throw new Error('reporting failure must not block recovery') },
  })
  return {
    contents, timers, dispose,
    gone: (reason = 'oom') => contents.emit('render-process-gone', {}, { reason, exitCode: 1 }),
    setAllowed: (value) => { allowed = value },
    advance: (ms) => { clock += ms },
    fire: () => { const [id, { fn, delay }] = [...timers][0]; timers.delete(id); clock += delay; fn() },
    reloads: () => reloads,
  }
}

test('reloads renderer after OOM, deduplicates pending recovery, retains budget across successful loads', () => {
  const f = fixture()
  f.gone(); f.gone()
  assert.equal(f.timers.size, 1)
  assert.equal([...f.timers.values()][0].delay, 500)
  f.fire()
  assert.equal(f.reloads(), 1)
  f.contents.emit('did-finish-load')
  f.gone('crashed')
  assert.equal([...f.timers.values()][0].delay, 1500)
  f.fire(); f.gone()
  assert.equal(f.reloads(), 2)
  assert.equal(f.timers.size, 0)
  f.advance(60_001); f.gone()
  assert.equal(f.timers.size, 1)
  f.dispose()
})

test('never reloads normal exits, untrusted/closing windows, or after destruction', () => {
  const f = fixture()
  f.gone('clean-exit'); f.gone('killed'); f.gone('integrity-failure')
  assert.equal(f.timers.size, 0)
  f.setAllowed(false); f.gone()
  assert.equal(f.timers.size, 0)
  f.setAllowed(true); f.gone(); f.setAllowed(false); f.fire()
  assert.equal(f.reloads(), 0)
  f.setAllowed(true); f.gone(); f.contents.emit('destroyed')
  assert.equal(f.timers.size, 0)
  assert.equal(f.contents.listenerCount('render-process-gone'), 0)
})
