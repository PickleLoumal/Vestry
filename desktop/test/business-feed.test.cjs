const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs')
const os = require('node:os')
const https = require('node:https')
const path = require('node:path')
const { execFileSync } = require('node:child_process')
const { Module } = require('node:module')
const { buildSync } = require('esbuild')
const { SemVer } = require('semver')
const { createClient } = require('electron-updater/out/providerFactory')
const { HttpError, HttpExecutor } = require('builder-util-runtime')

const mod = new Module(path.resolve(__dirname, '../src/github-update-provider-fixture.cjs'))
mod.filename = mod.id
mod.paths = Module._nodeModulePaths(path.resolve(__dirname, '../src'))
mod._compile(buildSync({ entryPoints: [path.resolve(__dirname, '../src/github-update-provider.ts')], bundle: true,
  platform: 'node', format: 'cjs', write: false, external: ['electron-updater'], logLevel: 'silent' }).outputFiles[0].text, mod.filename)
const { ChannelGitHubProvider } = mod.exports

const manifest = 'version: 0.2.99\nfiles:\n  - url: Vestry-0.2.99-arm64.zip\n    sha512: test\nstagingPercentage: 100\n'
const atomFor = tags => `<feed>${tags.map(tag => `<entry><title>${tag}</title><link href="https://github.com/PickleLoumal/Vestry-Releases/releases/tag/${tag}"/><content>Release ${tag}</content></entry>`).join('')}</feed>`

function fixture({ channel = 'beta', tags = ['v0.2.99'], readManifest = async () => manifest,
  readFeed = async () => atomFor(tags), fullChangelog = false } = {}) {
  const requests = []
  const updater = { allowPrerelease: channel !== 'latest', channel, currentVersion: new SemVer('0.2.98'), fullChangelog }
  const provider = createClient({ provider: 'custom', updateProvider: ChannelGitHubProvider,
    owner: 'PickleLoumal', repo: 'Vestry-Releases', channel }, updater,
    { platform: 'darwin', executor: { request: async options => {
      requests.push(options.path)
      if (options.path.endsWith('.atom')) return readFeed()
      if (options.path.endsWith('/latest')) return JSON.stringify({ tag_name: 'v0.2.99' })
      return readManifest(options)
    } } })
  return { provider, requests, manifests: () => requests.filter(name => name.endsWith('.yml')) }
}

test('the production custom provider skips business tags and resolves beta and stable apps', async () => {
  for (const channel of ['beta', 'latest']) {
    const f = fixture({ channel, tags: ['business-beta-0.2.99', 'business-stable-0.2.99', 'v0.2.99', 'v0.2.98'] })
    const result = await f.provider.getLatestVersion()
    assert.equal(result.tag, 'v0.2.99')
    assert.equal(result.stagingPercentage, 100)
    assert.deepEqual(f.manifests(), [`/PickleLoumal/Vestry-Releases/releases/download/v0.2.99/${channel}-mac.yml`])
    const url = f.provider.resolveFiles(result)[0].url
    assert.equal(url.pathname, '/PickleLoumal/Vestry-Releases/releases/download/v0.2.99/Vestry-0.2.99-arm64.zip')
    const maps = f.provider.getBlockMapFiles(url, '0.2.98', '0.2.99')
    assert.ok(maps[0].pathname.endsWith('/Vestry-0.2.98-arm64.zip.blockmap'))
    assert.ok(maps[1].pathname.endsWith('/Vestry-0.2.99-arm64.zip.blockmap'))
  }
})

for (const status of [400, 401, 403, 404]) {
  test(`permanent beta HTTP ${status} preserves the error after one manifest request`, async () => {
    const failure = new HttpError(status)
    const f = fixture({ readManifest: async () => { throw failure } })
    await assert.rejects(f.provider.getLatestVersion(), error => error === failure)
    assert.equal(f.manifests().length, 1)
    assert.ok(f.manifests().every(name => name.endsWith('/beta-mac.yml')))
  })
}

test('an Electron network change retries only beta and can recover', async () => {
  let attempts = 0
  const f = fixture({ readManifest: async () => {
    if (++attempts === 1) throw new Error('net::ERR_NETWORK_CHANGED')
    return manifest
  } })
  const result = await f.provider.getLatestVersion()
  assert.equal(result.version, '0.2.99')
  assert.equal(f.manifests().length, 2)
  assert.equal(new Set(f.manifests()).size, 1)
})

test('repeated transport failures stop after two attempts and the next check can recover', async () => {
  const failure = new Error('net::ERR_CONNECTION_RESET')
  let broken = true
  const f = fixture({ readManifest: async () => { if (broken) throw failure; return manifest } })
  await assert.rejects(f.provider.getLatestVersion(), error => error === failure)
  assert.equal(f.manifests().length, 2)
  broken = false
  assert.equal((await f.provider.getLatestVersion()).version, '0.2.99')
  assert.equal(f.manifests().length, 3)
})

test('a temporary server error gets one retry, and stable keeps its channel too', async () => {
  let attempts = 0
  const f = fixture({ channel: 'latest', readManifest: async () => {
    if (++attempts === 1) throw new HttpError(503)
    return manifest
  } })
  assert.equal((await f.provider.getLatestVersion()).version, '0.2.99')
  assert.equal(f.manifests().length, 2)
  assert.ok(f.manifests().every(name => name.endsWith('/latest-mac.yml')))
})

test('malformed metadata does not trigger a network retry or channel fallback', async () => {
  const f = fixture({ readManifest: async () => 'files: [' })
  await assert.rejects(f.provider.getLatestVersion(), { code: 'ERR_UPDATER_INVALID_UPDATE_INFO' })
  assert.equal(f.manifests().length, 1)
})

test('a temporary Atom feed error uses the same bounded request recovery', async () => {
  let attempts = 0
  const f = fixture({ readFeed: async () => {
    if (++attempts === 1) throw Object.assign(new Error('socket closed'), { code: 'ECONNRESET' })
    return atomFor(['v0.2.99'])
  } })
  assert.equal((await f.provider.getLatestVersion()).version, '0.2.99')
  assert.equal(f.requests.filter(name => name.endsWith('.atom')).length, 2)
  assert.equal(f.manifests().length, 1)
})

test('prerelease tag selection retains the explicitly selected metadata channel', async () => {
  const f = fixture({ channel: 'beta', tags: ['business-beta-0.2.99', 'v0.3.0-alpha.1', 'v0.3.0-beta.1'] })
  assert.equal((await f.provider.getLatestVersion()).tag, 'v0.3.0-beta.1')
  assert.deepEqual(f.manifests(), ['/PickleLoumal/Vestry-Releases/releases/download/v0.3.0-beta.1/beta-mac.yml'])
})

test('release notes skip business tags and cover the full changelog', async () => {
  const f = fixture({ tags: ['business-beta-0.2.99', 'v0.3.0', 'v0.2.99', 'v0.2.98'], fullChangelog: true })
  const result = await f.provider.getLatestVersion()
  assert.equal(result.releaseName, 'v0.3.0')
  assert.deepEqual(result.releaseNotes.map(note => note.version), ['0.3.0', '0.2.99'])
})

test('a stable release absent from the Atom window still resolves via the latest tag', async () => {
  const f = fixture({ channel: 'latest', tags: ['business-beta-0.2.99'] })
  const result = await f.provider.getLatestVersion()
  assert.equal(result.tag, 'v0.2.99')
  assert.equal(result.releaseNotes, undefined)
  assert.equal(f.manifests().length, 1)
})

test('actual HTTPS manifest body timeout recovers, while an actual 404 is never retried', async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-channel-https-'))
  let server
  try {
    const key = path.join(directory, 'tls.key'), cert = path.join(directory, 'tls.crt')
    execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', key, '-out', cert,
      '-subj', '/CN=localhost', '-days', '1', '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1'], { stdio: 'ignore' })
    const ca = fs.readFileSync(cert)
    let manifestRequests = 0, missing = false
    server = https.createServer({ key: fs.readFileSync(key), cert: ca }, (request, response) => {
      if (request.url.endsWith('.atom')) { response.end(atomFor(['v0.2.99'])); return }
      manifestRequests++
      if (missing) { response.writeHead(404); response.end(); return }
      if (manifestRequests === 1) { response.writeHead(200); response.write('version:'); return }
      response.end(manifest)
    })
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
    // Use the pinned updater's real HttpExecutor response/body handling against isolated TLS.
    class LocalExecutor extends HttpExecutor {
      createRequest(options, callback) {
        return https.request({ ...options, hostname: '127.0.0.1', port: server.address().port, ca }, callback)
      }
      request(options, token) { return super.request({ ...options, timeout: 200 }, token) }
    }
    const provider = createClient({ provider: 'custom', updateProvider: ChannelGitHubProvider,
      owner: 'PickleLoumal', repo: 'Vestry-Releases', channel: 'beta' },
      { allowPrerelease: true, channel: 'beta', currentVersion: new SemVer('0.2.98'), fullChangelog: false },
      { platform: 'darwin', executor: new LocalExecutor() })
    assert.equal((await provider.getLatestVersion()).version, '0.2.99')
    assert.equal(manifestRequests, 2)
    missing = true
    await assert.rejects(provider.getLatestVersion(), { statusCode: 404 })
    assert.equal(manifestRequests, 3)
  } finally {
    if (server?.listening) { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)) }
    fs.rmSync(directory, { recursive: true, force: true })
  }
})
