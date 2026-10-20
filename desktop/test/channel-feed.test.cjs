const assert = require('node:assert/strict')
const test = require('node:test')
const { createClient } = require('electron-updater/out/providerFactory')
const { CancellationToken } = require('builder-util-runtime')

test('standard generic provider resolves channel metadata to immutable signed artifact URLs', async () => {
  const { prepareChannelFeed } = await import('../scripts/prepare-channel-feed.mjs')
  for (const channel of ['beta', 'latest']) {
    const legacy = 'version: 1.1.0\nfiles:\n  - url: Vestry-1.1.0-arm64.zip\n    sha512: checksum\npath: Vestry-1.1.0-arm64.zip\nsha512: checksum\nstagingPercentage: 10\n'
    const manifest = prepareChannelFeed(legacy, 'PickleLoumal/Vestry-Releases', 'v1.1.0')
    const requests = []
    const provider = createClient({ provider: 'generic', url: 'https://example.com/channel/', channel }, { channel }, {
      platform: 'darwin', executor: { request: async options => { requests.push(options.path); return manifest } },
    })
    const info = await provider.getLatestVersion(new CancellationToken())
    assert.equal(info.version, '1.1.0'); assert.equal(info.stagingPercentage, 10)
    assert.ok(requests[0].startsWith(`/channel/${channel}-mac.yml`))
    assert.equal(provider.resolveFiles(info)[0].url.href, 'https://github.com/PickleLoumal/Vestry-Releases/releases/download/v1.1.0/Vestry-1.1.0-arm64.zip')
    assert.ok(legacy.includes('url: Vestry-'), 'legacy version-tag manifest remains valid for old clients')
  }
  assert.throws(() => prepareChannelFeed('version: 1.0.0\npath: x.zip', 'owner/repo', 'v1.1.0'), /version/)
  assert.throws(() => prepareChannelFeed('version: 1.1.0\npath: ../x.zip', 'owner/repo', 'v1.1.0'), /release-local/)
})

test('retirement refuses full releases missing a previously delivered business patch', async () => {
  const { assertIncludedPackage } = await import('../scripts/check-retired-business-releases.mjs')
  const { gzipSync } = require('node:zlib')
  const source = 'a'.repeat(40), target = 'b'.repeat(40)
  const pkg = gzipSync(JSON.stringify({ sourceSha: source }))
  assert.equal(assertIncludedPackage(pkg, target, (old, next) => old === source && next === target), source)
  assert.throws(() => assertIncludedPackage(pkg, target, () => false), /not included/)
  assert.throws(() => assertIncludedPackage(gzipSync('{}'), target, () => true), /identity/)
})
