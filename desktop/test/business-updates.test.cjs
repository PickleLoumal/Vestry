const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const https = require('node:https')
const tls = require('node:tls')
const { execFileSync } = require('node:child_process')
const { Module } = require('node:module')
const { gzipSync } = require('node:zlib')
const test = require('node:test')
const { buildSync } = require('esbuild')

const mod = new Module(path.resolve(__dirname, '../src/business-updates-fixture.cjs'))
mod.filename = mod.id
mod.paths = Module._nodeModulePaths(path.resolve(__dirname, '../src'))
mod._compile(buildSync({ entryPoints: [path.resolve(__dirname, '../src/business-updates.ts')], bundle: true,
  platform: 'node', format: 'cjs', write: false, external: ['tuf-js'], logLevel: 'silent' }).outputFiles[0].text, mod.filename)
const { BusinessUpdates } = mod.exports
const publisher = import('../scripts/business-updates.mjs')

async function fixture() {
  const { initializeKeys, publishMetadata, sha256 } = await publisher
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-business-'))
  const baseline = path.join(root, 'baseline')
  const home = path.join(root, 'updates')
  const repository = path.join(root, 'repository')
  const keys = path.join(root, 'keys')
  fs.mkdirSync(path.join(baseline, 'vestry/desktop'), { recursive: true })
  fs.writeFileSync(path.join(baseline, 'vestry/__init__.py'), '')
  fs.writeFileSync(path.join(baseline, 'vestry/desktop/serve.py'), 'immutable launcher')
  fs.writeFileSync(path.join(baseline, 'vestry/stale.py'), 'removed by full snapshot')
  fs.mkdirSync(path.join(baseline, 'vestry/presentation'), { recursive: true })
  fs.writeFileSync(path.join(baseline, 'vestry/presentation/app.py'), 'old business')
  const contract = { format: 1, appVersion: '0.2.97', baseSha: 'a'.repeat(40), frozenFingerprint: 'b'.repeat(64) }
  fs.writeFileSync(path.join(baseline, 'business-update-contract.json'), JSON.stringify(contract))
  const rootFile = path.join(baseline, 'business-update-root.json')
  initializeKeys(keys, rootFile)
  fs.writeFileSync(path.join(root, 'user-ledger'), 'preserve this exact data')
  const cert = path.join(root, 'tls.crt'), key = path.join(root, 'tls.key')
  execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', key, '-out', cert,
    '-subj', '/CN=localhost', '-days', '1', '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1'], { stdio: 'ignore' })
  const oldCAs = tls.getCACertificates('default')
  tls.setDefaultCACertificates([...oldCAs, fs.readFileSync(cert, 'utf8')])
  const requests = []
  let interruptBody = 0
  const server = https.createServer({ cert: fs.readFileSync(cert), key: fs.readFileSync(key) }, (req, res) => {
    const name = path.basename(req.url)
    requests.push(name)
    const file = path.join(repository, name)
    if (!fs.existsSync(file)) { res.writeHead(404); res.end(); return }
    if (interruptBody && name.endsWith('.business.json.gz')) {
      interruptBody--
      res.writeHead(200)
      res.write(fs.readFileSync(file).subarray(0, 1))
      return
    }
    res.end(fs.readFileSync(file))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  const url = `https://127.0.0.1:${server.address().port}/`
  const restarts = [], events = []
  let busy = false, failure = false, completes = 0
  const runtime = { isStopping: () => false, prepare: async () => !busy,
    complete: () => { completes++ }, onEvent: (event, fields) => events.push({ event, ...fields }),
    restart: async (backend, sourceSha, id) => {
      restarts.push({ backend, sourceSha, id })
      if (failure && id) throw new Error('Candidate startup failed')
    } }
  const manager = () => new BusinessUpdates(baseline, home, { enabled: true, repositoryUrl: url }, runtime)
  const publish = (version = 1, changes = {}) => {
    const pkg = { ...contract, sourceSha: 'c'.repeat(40), files: { 'vestry/__init__.py': '', 'vestry/presentation/app.py': 'new business' }, ...changes }
    const packed = gzipSync(Buffer.from(JSON.stringify(pkg)))
    publishMetadata(repository, rootFile, keys, packed, contract.appVersion, pkg.sourceSha, version)
    return sha256(packed)
  }
  return { root, baseline, home, repository, keys, rootFile, url, contract, requests, restarts, events, runtime, publish, manager,
    set busy(value) { busy = value }, set failure(value) { failure = value }, get completes() { return completes },
    set interruptBody(value) { interruptBody = Number(value) },
    async cleanup() { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); tls.setDefaultCACertificates(oldCAs); fs.rmSync(root, { recursive: true, force: true }) } }
}

test('actual HTTPS TUF download verifies and swaps a complete snapshot while preserving launcher and data', async () => {
  const f = await fixture()
  try {
    const id = f.publish()
    const updater = f.manager()
    await updater.check()
    const selected = updater.boot()
    assert.equal(selected.bundleId, id)
    assert.equal(fs.readFileSync(path.join(selected.backendRoot, 'vestry/presentation/app.py'), 'utf8'), 'new business')
    assert.equal(fs.existsSync(path.join(selected.backendRoot, 'vestry/stale.py')), false)
    assert.equal(fs.readFileSync(path.join(selected.backendRoot, 'vestry/desktop/serve.py'), 'utf8'), 'immutable launcher')
    assert.equal(fs.readFileSync(path.join(f.root, 'user-ledger'), 'utf8'), 'preserve this exact data')
    assert.equal(fs.readFileSync(path.join(f.baseline, 'vestry/presentation/app.py'), 'utf8'), 'old business')
    assert.ok(f.requests.includes('timestamp.json'))
    assert.ok(f.requests.includes(`${id}.business.json.gz`))
    assert.equal(f.restarts.length, 1)
    assert.equal(f.completes, 1)
    const offline = f.manager().boot()
    assert.equal(offline.bundleId, id, 'offline boot uses verified archive without any fetch')
  } finally { await f.cleanup() }
})

test('a timeout after target headers retries the verified download before any activation', async () => {
  const f = await fixture()
  const timeout = AbortSignal.timeout
  AbortSignal.timeout = () => timeout(200)
  try {
    const id = f.publish()
    f.interruptBody = true
    const updater = f.manager()
    await updater.check()
    assert.equal(updater.boot().bundleId, id)
    assert.equal(f.requests.filter(name => name === `${id}.business.json.gz`).length, 2)
    assert.equal(f.restarts.length, 1)
    assert.equal(f.completes, 1)
    assert.equal(fs.readFileSync(path.join(f.root, 'user-ledger'), 'utf8'), 'preserve this exact data')
  } finally {
    AbortSignal.timeout = timeout
    await f.cleanup()
  }
})

test('repeated body timeouts are bounded and the next poll can still activate', async () => {
  const f = await fixture()
  const timeout = AbortSignal.timeout
  AbortSignal.timeout = () => timeout(200)
  try {
    const id = f.publish()
    f.interruptBody = 2
    const updater = f.manager()
    await assert.rejects(updater.check(), /timeout|aborted/i)
    assert.equal(f.requests.filter(name => name === `${id}.business.json.gz`).length, 2)
    assert.equal(updater.boot().backendRoot, f.baseline)
    assert.equal(f.restarts.length, 0)
    assert.equal(f.completes, 0)
    assert.equal(f.events.filter(e => e.event === 'download_retry').length, 1)
    await updater.check()
    assert.equal(updater.boot().bundleId, id)
    assert.equal(f.restarts.length, 1)
  } finally {
    AbortSignal.timeout = timeout
    await f.cleanup()
  }
})

test('busy runtime defers activation and reuses hash-verified cached download', async () => {
  const f = await fixture()
  try {
    const id = f.publish(); f.busy = true
    const updater = f.manager()
    await updater.check()
    assert.equal(f.restarts.length, 0)
    f.busy = false
    await updater.check()
    assert.equal(f.restarts.length, 1)
    assert.equal(f.requests.filter(name => name === `${id}.business.json.gz`).length, 1)
  } finally { await f.cleanup() }
})

test('failed candidate restores previous code only and never retries the failed digest', async () => {
  const f = await fixture()
  try {
    f.publish(); f.failure = true
    const updater = f.manager()
    await updater.check()
    assert.deepEqual(f.restarts.map(r => !!r.id), [true, false])
    assert.equal(updater.boot().backendRoot, f.baseline)
    await updater.check()
    assert.equal(f.restarts.length, 2)
    assert.equal(fs.readFileSync(path.join(f.root, 'user-ledger'), 'utf8'), 'preserve this exact data')
  } finally { await f.cleanup() }
})

test('TUF rejects a modified payload before runtime preparation', async () => {
  const f = await fixture()
  try {
    const id = f.publish()
    fs.appendFileSync(path.join(f.repository, `${id}.business.json.gz`), 'tampered')
    await assert.rejects(f.manager().check(), /length|length mismatch|Max length|hash/i)
    assert.equal(f.restarts.length, 0)
    assert.equal(f.requests.filter(name => name === `${id}.business.json.gz`).length, 1)
    assert.equal(f.events.filter(event => event.event === 'download_retry').length, 0)
  } finally { await f.cleanup() }
})

test('TUF rejects unsigned metadata edits and replay of older repository versions', async () => {
  const f = await fixture()
  try {
    f.publish(1)
    const timestamp = fs.readFileSync(path.join(f.repository, 'timestamp.json'))
    f.publish(2)
    const updater = f.manager()
    await updater.check()
    fs.writeFileSync(path.join(f.repository, 'timestamp.json'), timestamp)
    await assert.rejects(updater.check(), /version|rollback/i)
    assert.equal(f.events.filter(event => event.event === 'download_retry').length, 0)
    f.publish(3)
    const edited = JSON.parse(fs.readFileSync(path.join(f.repository, 'timestamp.json')))
    edited.signed.expires = '2099-01-01T00:00:00Z'
    fs.writeFileSync(path.join(f.repository, 'timestamp.json'), JSON.stringify(edited))
    await assert.rejects(updater.check(), /signature|signed by|verify|threshold/i)
    assert.equal(f.events.filter(event => event.event === 'download_retry').length, 0)
  } finally { await f.cleanup() }
})

test('interrupted trial is rejected on offline restart', async () => {
  const f = await fixture()
  try {
    const id = f.publish()
    const updater = f.manager()
    await updater.check()
    fs.writeFileSync(path.join(f.home, 'selection.json'), JSON.stringify({ active: null, previous: null, trial: id, rejected: [] }))
    const boot = f.manager().boot()
    assert.equal(boot.backendRoot, f.baseline)
    assert.ok(JSON.parse(fs.readFileSync(path.join(f.home, 'selection.json'))).rejected.includes(id))
  } finally { await f.cleanup() }
})

test('signed but incompatible or traversal-containing packages cannot execute', async () => {
  const f = await fixture()
  try {
    f.publish(1, { frozenFingerprint: 'd'.repeat(64) })
    const updater = f.manager()
    await assert.rejects(updater.check(), /incompatible/)
    f.publish(2, { files: { 'vestry/__init__.py': '', 'vestry/presentation/app.py': '', 'vestry/../../escape.py': 'bad' } })
    await assert.rejects(updater.check(), /Invalid business file/)
    assert.equal(f.restarts.length, 0)
  } finally { await f.cleanup() }
})

test('freshness renewal retains the same signed target and cannot authorize replacement code', async () => {
  const f = await fixture()
  try {
    const { refreshFreshness } = await publisher
    const id = f.publish(1)
    const updater = f.manager()
    await updater.check()
    const signedTarget = fs.readFileSync(path.join(f.repository, '1.targets.json'))
    await refreshFreshness(f.url, f.repository, f.rootFile, f.keys, 2)
    assert.deepEqual(fs.readFileSync(path.join(f.repository, '1.targets.json')), signedTarget)
    await updater.check()
    assert.equal(updater.boot().bundleId, id)
    assert.equal(f.restarts.length, 1)
    assert.equal(JSON.parse(fs.readFileSync(path.join(f.repository, '2.snapshot.json'))).signed.meta['targets.json'].version, 1)
  } finally { await f.cleanup() }
})

test('root key ids follow the canonical TUF key format', async () => {
  const f = await fixture()
  try {
    const { canonicalize } = await import('@tufjs/canonical-json')
    const crypto = require('node:crypto')
    const root = JSON.parse(fs.readFileSync(f.rootFile))
    for (const [id, key] of Object.entries(root.signed.keys)) {
      assert.equal(id, crypto.createHash('sha256').update(canonicalize(key)).digest('hex'))
    }
  } finally { await f.cleanup() }
})

test('offline root renewal is accepted through the existing TUF trust chain and rejects an unrelated key', async () => {
  const f = await fixture()
  try {
    const { renewRoot, initializeKeys } = await publisher
    f.publish(1)
    const updater = f.manager()
    await updater.check()
    renewRoot(f.rootFile, f.keys, path.join(f.repository, '2.root.json'))
    await updater.check()
    assert.equal(JSON.parse(fs.readFileSync(path.join(f.home, 'metadata/root.json'))).signed.version, 2)
    assert.equal(f.restarts.length, 1, 'trust renewal does not reinstall unchanged business code')
    const unrelated = path.join(f.root, 'unrelated-keys')
    initializeKeys(unrelated, path.join(f.root, 'unrelated-root.json'))
    const rejected = path.join(f.root, 'rejected-root.json')
    assert.throws(() => renewRoot(f.rootFile, unrelated, rejected), /signed by 0\/1 keys/)
    assert.equal(fs.existsSync(rejected), false)
  } finally { await f.cleanup() }
})

test('runtime cache survives version-only changes and invalidates dependency changes', async () => {
  const { runtimeCacheKey } = await import('../scripts/runtime-cache-key.mjs')
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-runtime-key-'))
  try {
    for (const file of ['requirements-runtime.lock', 'requirements-runtime-build.lock']) {
      fs.mkdirSync(path.join(root, 'desktop'), { recursive: true })
      fs.writeFileSync(path.join(root, 'desktop', file), 'fixed dependencies')
    }
    fs.mkdirSync(path.join(root, 'desktop/scripts'))
    for (const file of ['prepare-resources.sh', 'prepare-genui-resources.sh', 'install-pg-contrib.sh', 'prune-runtime-bytecode.sh']) {
      fs.writeFileSync(path.join(root, 'desktop/scripts', file), 'fixed assembler')
    }
    fs.writeFileSync(path.join(root, 'uv.lock'), 'version = "0.2.97"')
    const before = runtimeCacheKey(root)
    fs.writeFileSync(path.join(root, 'uv.lock'), 'version = "0.2.98"')
    assert.equal(runtimeCacheKey(root), before)
    fs.appendFileSync(path.join(root, 'desktop/requirements-runtime.lock'), 'new runtime dependency')
    assert.notEqual(runtimeCacheKey(root), before)
  } finally { fs.rmSync(root, { recursive: true, force: true }) }
})
