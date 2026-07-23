const assert = require('node:assert/strict')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const { pathToFileURL } = require('node:url')

async function loadScript(name) {
  return import(pathToFileURL(path.join(__dirname, '..', 'scripts', name)).href)
}

test('release version synchronization updates every derived version', async () => {
  const { checkReleaseVersion, syncReleaseVersion } = await loadScript(
    'sync-release-version.mjs'
  )
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-version-'))
  fs.mkdirSync(path.join(directory, 'desktop'))
  fs.writeFileSync(path.join(directory, 'VERSION'), '0.0.0\n')
  fs.writeFileSync(
    path.join(directory, 'pyproject.toml'),
    '[project]\nname = "vestry"\nversion = "0.0.0"\n'
  )
  fs.writeFileSync(
    path.join(directory, 'uv.lock'),
    '[[package]]\nname = "vestry"\nversion = "0.0.0"\n'
  )
  fs.mkdirSync(path.join(directory, 'vestry'))
  fs.writeFileSync(
    path.join(directory, 'vestry', '_version.py'),
    '__version__ = "0.0.0"\n'
  )
  fs.writeFileSync(
    path.join(directory, 'desktop', 'package.json'),
    JSON.stringify({ name: 'desktop', version: '0.0.0' })
  )
  fs.writeFileSync(
    path.join(directory, 'desktop', 'package-lock.json'),
    JSON.stringify({ version: '0.0.0', packages: { '': { version: '0.0.0' } } })
  )

  syncReleaseVersion('1.2.3-beta.4', directory)

  assert.equal(fs.readFileSync(path.join(directory, 'VERSION'), 'utf8').trim(), '1.2.3-beta.4')
  assert.equal(
    JSON.parse(fs.readFileSync(path.join(directory, 'desktop', 'package.json'))).version,
    '1.2.3-beta.4'
  )
  const lock = JSON.parse(
    fs.readFileSync(path.join(directory, 'desktop', 'package-lock.json'))
  )
  assert.equal(lock.version, '1.2.3-beta.4')
  assert.equal(lock.packages[''].version, '1.2.3-beta.4')
  assert.match(fs.readFileSync(path.join(directory, 'pyproject.toml'), 'utf8'), /1\.2\.3-beta\.4/)
  assert.match(fs.readFileSync(path.join(directory, 'uv.lock'), 'utf8'), /1\.2\.3-beta\.4/)
  assert.match(
    fs.readFileSync(path.join(directory, 'vestry', '_version.py'), 'utf8'),
    /1\.2\.3-beta\.4/
  )
  assert.doesNotThrow(() => checkReleaseVersion('1.2.3-beta.4', directory))
  assert.throws(() => checkReleaseVersion('1.2.4', directory), /does not match/)
})

test('update manifest validation pins version, checksum, and staged rollout', async () => {
  const { prepareUpdateManifest } = await loadScript('prepare-update-manifest.mjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-update-'))
  const artifactName = 'Vestry-1.2.3-arm64.zip'
  const artifact = path.join(directory, artifactName)
  fs.writeFileSync(artifact, 'signed update archive')
  const sha512 = crypto.createHash('sha512').update(fs.readFileSync(artifact)).digest('base64')
  const manifest = path.join(directory, 'beta-mac.yml')
  fs.writeFileSync(
    manifest,
    `version: 1.2.3\nfiles:\n  - url: ${artifactName}\n    sha512: ${sha512}\n`
  )

  const result = prepareUpdateManifest(manifest, '1.2.3', 25)

  assert.deepEqual(result, {
    version: '1.2.3',
    artifactName,
    stagingPercentage: 25,
  })
  assert.match(fs.readFileSync(manifest, 'utf8'), /stagingPercentage: 25/)
})

test('update policy requires explicit download and install for both channels', () => {
  const { resolveUpdatePolicy } = require('../dist/update-policy.js')

  assert.deepEqual(resolveUpdatePolicy('beta'), {
    feedChannel: 'beta',
    allowPrerelease: true,
    autoDownload: false,
    autoInstallOnAppQuit: false,
    allowDowngrade: false,
  })
  assert.deepEqual(resolveUpdatePolicy('stable'), {
    feedChannel: 'latest',
    allowPrerelease: false,
    autoDownload: false,
    autoInstallOnAppQuit: false,
    allowDowngrade: false,
  })
})
