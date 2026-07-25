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

test('macOS signing discovers only Mach-O code with bounded inspection', async () => {
  const {
    discoverSignTargets,
    isMachOMagic,
    mapWithConcurrency,
    requireInspectionConcurrency,
  } = require('../scripts/sign-macos.cjs')
  let activeTasks = 0
  let maximumActiveTasks = 0

  await mapWithConcurrency(
    Array.from({ length: 24 }, (_, index) => index),
    3,
    async () => {
      activeTasks += 1
      maximumActiveTasks = Math.max(maximumActiveTasks, activeTasks)
      await new Promise((resolve) => setTimeout(resolve, 2))
      activeTasks -= 1
    }
  )

  assert.equal(maximumActiveTasks, 3)
  assert.equal(requireInspectionConcurrency(undefined), 64)
  assert.equal(requireInspectionConcurrency('16'), 16)
  assert.throws(() => requireInspectionConcurrency('0'), /between 1 and 256/)
  assert.throws(() => requireInspectionConcurrency('257'), /between 1 and 256/)

  assert.equal(isMachOMagic(Buffer.from('cffaedfe', 'hex')), true)
  assert.equal(isMachOMagic(Buffer.from('cafebabe', 'hex')), true)
  assert.equal(isMachOMagic(Buffer.from('00000000', 'hex')), false)

  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sign-scan-'))
  const framework = path.join(directory, 'Runtime.framework')
  fs.mkdirSync(framework)
  const executable = path.join(directory, 'python3')
  const library = path.join(framework, 'Runtime')
  const bytecode = path.join(directory, 'module.pyc')
  const text = path.join(directory, 'module.py')
  fs.writeFileSync(executable, Buffer.from('cffaedfe00000000', 'hex'))
  fs.writeFileSync(library, Buffer.from('cafebabe00000000', 'hex'))
  fs.writeFileSync(bytecode, Buffer.from('a70d0d0a00000000', 'hex'))
  fs.writeFileSync(text, 'print("not native code")\n')

  const scan = await discoverSignTargets(directory, { concurrency: 2 })

  assert.equal(scan.fileCount, 4)
  assert.equal(scan.machOCount, 2)
  assert.equal(scan.bundleCount, 1)
  assert.deepEqual(
    new Set(scan.targets),
    new Set([executable, library, framework])
  )
})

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

test('public app config is built from independent validated release values', async () => {
  const { buildPublicAppConfig, writePublicAppConfig } = await loadScript(
    'prepare-public-app-config.mjs'
  )
  const environment = {
    RELEASE_CHANNEL: 'beta',
    VITE_SUPABASE_URL: 'https://vestry.supabase.co',
    VITE_SUPABASE_PUBLISHABLE_KEY: 'sb_publishable_test',
    VITE_SENTRY_DSN: 'https://renderer@o123.ingest.de.sentry.io/1',
    SENTRY_DESKTOP_DSN: 'https://desktop@o123.ingest.de.sentry.io/2',
    SENTRY_SIDECAR_DSN: 'https://sidecar@o123.ingest.de.sentry.io/3',
  }

  const config = buildPublicAppConfig(environment)

  assert.equal(config.supabaseUrl, environment.VITE_SUPABASE_URL)
  assert.equal(
    config.supabasePublishableKey,
    environment.VITE_SUPABASE_PUBLISHABLE_KEY
  )
  assert.deepEqual(config.sentry, {
    enabled: true,
    desktopDsn: environment.SENTRY_DESKTOP_DSN,
    sidecarDsn: environment.SENTRY_SIDECAR_DSN,
    environment: 'beta',
  })
  assert.deepEqual(config.updates, {
    enabled: true,
    checkIntervalHours: 4,
    channel: 'beta',
  })

  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-app-config-'))
  const output = path.join(directory, 'config', 'app-config.json')
  writePublicAppConfig(output, environment)
  assert.deepEqual(JSON.parse(fs.readFileSync(output, 'utf8')), config)
  assert.equal(fs.statSync(output).mode & 0o777, 0o600)

  assert.throws(
    () =>
      buildPublicAppConfig({
        ...environment,
        SENTRY_SIDECAR_DSN: 'https://sidecar@o456.ingest.de.sentry.io/3',
      }),
    /Sentry DSNs must share one DE ingestion host/
  )
  assert.throws(
    () =>
      buildPublicAppConfig({
        ...environment,
        VITE_SUPABASE_PUBLISHABLE_KEY: 'broken\nkey',
      }),
    /must not contain control characters/
  )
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
