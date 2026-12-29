const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')

const script = import('../scripts/release-assets.mjs')
const tag = 'v0.5.50'
const source = 'a'.repeat(40)
const body = 'Notes\n\nBuild provenance: `' + source + '`\n'

async function fixture(t) {
  const { inventory, packages } = await script
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'release test '))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const notes = path.join(dir, 'notes')
  fs.writeFileSync(notes, body)
  const names = [...packages(tag.slice(1), 'beta'), 'appcast.xml', 'Vestry0.5.50-0.5.49.delta']
  for (const name of names) fs.writeFileSync(path.join(dir, name), 'verified ' + name)
  const local = await inventory(dir, names)
  const assets = names.map((name, id) => ({ id, name, ...local.get(name), state: 'uploaded' }))
  const release = { id: 8, tag_name: tag, body, prerelease: true, draft: true, published_at: null }
  return { request: { repo: 'org/releases', tag, source, beta: true, dir, notes, local }, assets, release, names }
}

test('reuses the entire signed release, checks submission and bytes before restoring', async t => {
  const { inventory, savePackages, restorePackages } = await script
  const { request: { dir, local }, names } = await fixture(t)
  const cache = path.join(dir, 'cache')
  const restore = id => restorePackages(dir, cache, id, names)
  assert.equal(await restore('apple'), false)
  savePackages(dir, cache, 'apple', local)
  for (const name of names) fs.unlinkSync(path.join(dir, name))
  await assert.rejects(restore('other'), /another Apple submission/)
  assert.equal(await restore('apple'), true)
  assert.deepEqual(await inventory(dir, names), local)
  fs.writeFileSync(path.join(cache, names[2]), 'stale blockmap')
  fs.unlinkSync(path.join(dir, names[0]))
  await assert.rejects(restore('apple'), /Invalid cached package/)
  assert.equal(fs.existsSync(path.join(dir, names[0])), false)
  fs.unlinkSync(path.join(cache, names[5]))
  await assert.rejects(restorePackages(dir, cache, 'apple', names.slice(0, -1)), /Incomplete/)
})

function github({ release, assets }, { initial = release, remote = assets, interrupted = false } = {}) {
  const writes = []
  const run = (...args) => {
    const [command, op, target, endpoint] = args
    if (op === '--paginate') {
      if (target.includes('/assets?')) return remote.map(a => JSON.stringify(a)).join('\n')
      return initial ? JSON.stringify(initial) : ''
    }
    if (op.endsWith('/releases/8')) return JSON.stringify(release)
    if (op.endsWith('/releases')) {
      assert.ok(args.includes('draft=true') && args.includes('body=' + body))
      writes.push('create draft')
      return JSON.stringify(release)
    }
    if (target === 'DELETE') {
      const id = Number(path.basename(endpoint))
      remote = remote.filter(a => a.id !== id)
      writes.push('delete ' + id)
      return ''
    }
    if (command === 'release' && op === 'upload') {
      for (const name of args.slice(5).map(file => path.basename(file))) {
        assert.ok(!remote.some(a => a.name === name))
        writes.push('upload ' + name)
        if (!interrupted) remote.push(assets.find(a => a.name === name))
      }
      return ''
    }
    assert.equal(target, 'PATCH')
    assert.ok(args.includes('draft=false') && args.includes('body=' + body))
    writes.push('publish')
    return JSON.stringify({ ...release, draft: false })
  }
  return { run, writes }
}

test('fresh release stages all files before publication and rejects incomplete readback', async t => {
  const { publish } = await script
  const f = await fixture(t)
  for (const interrupted of [true, false]) {
    const { run, writes } = github(f, { initial: null, remote: [], interrupted })
    if (interrupted) assert.throws(() => publish(f.request, run), /Missing release assets/)
    else publish(f.request, run)
    assert.deepEqual(writes, ['create draft', ...f.names.map(name => 'upload ' + name), ...(interrupted ? [] : ['publish'])])
  }
})

test('interrupted draft repairs starter, same-size stale blockmap and missing delta only', async t => {
  const { publish } = await script
  const f = await fixture(t)
  const remote = structuredClone(f.assets)
  Object.assign(remote[0], { state: 'starter', size: 0, digest: null })
  remote[2].digest = 'sha256:old'
  remote.pop()
  const { run, writes } = github(f, { remote })
  publish(f.request, run)
  assert.deepEqual(writes, ['delete 0', 'delete 2', ...[0, 2, 5].map(i => 'upload ' + f.names[i]), 'publish'])
})

test('public, foreign, changed visibility and unknown files cannot be overwritten', async t => {
  const { publish } = await script
  const f = await fixture(t)
  const initial = { ...f.release }
  const remote = [{ ...f.assets[0], state: 'starter' }]
  for (const variant of [{ body: 'other' }, { prerelease: false }, { published_at: 'yesterday' }, { draft: false }]) {
    const { run, writes } = github(f, { initial: { ...initial, ...variant }, remote })
    assert.throws(() => publish(f.request, run), /changed|mismatch/)
    assert.deepEqual(writes, [])
  }
  const unknown = github(f, { remote: [...remote, { name: 'unexpected' }] })
  assert.throws(() => publish(f.request, unknown.run), /Unexpected/)
  assert.deepEqual(unknown.writes, [])
  f.release.draft = false
  const changed = github(f, { initial, remote })
  assert.throws(() => publish(f.request, changed.run), /changed/)
  assert.deepEqual(changed.writes, [])
  const exact = github(f)
  publish(f.request, exact.run)
  assert.deepEqual(exact.writes, [])
})

test('lost upload response rechecks the draft and sends only missing assets', async t => {
  const { publish } = await script
  const f = await fixture(t)
  const { run, writes } = github(f, { remote: [] })
  let batches = 0
  publish(f.request, (...args) => {
    if (args[1] === 'upload' && ++batches === 1) {
      run(...args.slice(0, 7))
      throw new Error('connection closed')
    }
    return run(...args)
  })
  assert.equal(batches, 2)
  assert.deepEqual(writes, [...f.names.map(name => 'upload ' + name), 'publish'])
})

test('a persistent upload failure stops after one retry without publication', async t => {
  const { publish } = await script
  const f = await fixture(t)
  const { run, writes } = github(f, { remote: [] })
  let batches = 0
  assert.throws(() => publish(f.request, (...args) => {
    if (args[1] === 'upload') {
      batches++
      throw new Error('offline')
    }
    return run(...args)
  }), /offline/)
  assert.equal(batches, 2)
  assert.deepEqual(writes, [])
})
