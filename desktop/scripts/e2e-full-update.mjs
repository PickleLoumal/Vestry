// Drive the real installed updater (Sparkle, or legacy Electron/Squirrel) without confirmation dialogs
// in an explicitly isolated test app. Requires old/new ZIPs, legacy-only blockmaps and a mounted-DMG
// installation prepared under the external probe root, or an explicitly allowed
// fresh internal Applications directory. Ledger data and reports stay external;
// native updater state belongs to the isolated application container.
import { localUpdateFeed } from './prepare-sparkle-appcast.mjs'
import { waitForBaseline } from './upgrade-readiness.mjs'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import http from 'node:http'
import crypto from 'node:crypto'
import { spawn, execFileSync } from 'node:child_process'
import { setTimeout as delay } from 'node:timers/promises'
import { deepStrictEqual } from 'node:assert/strict'
import { upgradeLedgerSnapshot } from './upgrade-ledger-snapshot.mjs'

const [appPath, artifacts, home, probe, oldVersion, newVersion, action = 'quit', baseline = 'fixture'] = process.argv.slice(2)
if (!probe || ![artifacts, home].every(value => value && path.resolve(value).startsWith(path.resolve(probe) + path.sep))) throw new Error('Expected isolated artifacts/home/probe paths')
const internalApplications = process.env.VESTRY_UPGRADE_APPLICATIONS
const internalApp = baseline === 'published' && process.env.VESTRY_UPGRADE_INTERNAL_INSTALL === 'true'
  && internalApplications && path.dirname(internalApplications) === path.join(os.homedir(), 'Applications')
  && /^\.vestry-upgrade-[A-Za-z0-9]+$/.test(path.basename(internalApplications))
  && appPath === path.join(internalApplications, 'Vestry.app')
if (!appPath || (!path.resolve(appPath).startsWith(path.resolve(probe) + path.sep) && !internalApp)) throw new Error('Expected an isolated upgrade application')
if (![oldVersion, newVersion].every(v => /^\d+\.\d+\.\d+(?:[-+][\w.-]+)?$/.test(v ?? '')) || !['quit', 'install'].includes(action)) throw new Error('Supply old/new versions and quit or install action')
if (!['fixture', 'published'].includes(baseline)) throw new Error('Baseline must be fixture or published')
// Native relaunch does not promise to preserve an isolated test environment.
// Published apps are tested through ordinary quit + an explicitly isolated reopen.
if (baseline === 'published' && action !== 'quit') throw new Error('Published baseline requires isolated quit/reopen')
const apiToken = process.env.SMOKE_ACCESS_TOKEN || process.env.UPDATE_E2E_API_TOKEN
if (!apiToken) throw new Error('Provide SMOKE_ACCESS_TOKEN or an explicit isolated fixture API token')
const zip = `Vestry-${newVersion}-arm64.zip`
const oldZip = `Vestry-${oldVersion}-arm64.zip`
fs.mkdirSync(home, { recursive: true, mode: 0o700 })
const cert = path.join(home, 'fixture.crt'), key = path.join(home, 'fixture.key')
execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', key, '-out', cert, '-subj', '/CN=localhost', '-days', '1'], { stdio: 'ignore' })
const length = fs.statSync(path.join(artifacts, zip)).size
const usesSparkle = fs.existsSync(path.join(appPath, 'Contents/Frameworks/Sparkle.framework'))
// Sparkle verifies its signed appcast; only legacy Squirrel uses this YAML hash.
let sha512
if (!usesSparkle) {
  const hash = crypto.createHash('sha512')
  for await (const chunk of fs.createReadStream(path.join(artifacts, zip))) hash.update(chunk)
  sha512 = hash.digest('base64')
}
let expectedDelta
const requests = []
const manifestRequests = []
let allowManifest
const manifestReady = new Promise(resolve => { allowManifest = resolve })
const server = http.createServer(async (req, res) => {
  const name = path.basename(new URL(req.url, 'http://localhost').pathname)
  if (usesSparkle && name === 'appcast.xml') {
    manifestRequests.push({ name, at: Date.now() })
    await manifestReady
    const feed = localUpdateFeed(fs.readFileSync(path.join(artifacts, 'appcast.xml'), 'utf8'), `http://127.0.0.1:${server.address().port}/`)
    expectedDelta = feed.deltas.get(oldVersion)
    res.setHeader('Content-Type', 'application/rss+xml')
    res.end(feed.xml)
    return
  }
  if (!usesSparkle && (name === 'beta-mac.yml' || name === 'latest-mac.yml')) {
    manifestRequests.push({ name, at: Date.now() })
    await manifestReady
    res.end(`version: ${newVersion}\nfiles:\n  - url: ${zip}\n    sha512: ${sha512}\n    size: ${length}\npath: ${zip}\nsha512: ${sha512}\nstagingPercentage: 100\nreleaseDate: '${new Date().toISOString()}'\n`)
    return
  }
  const allowed = usesSparkle ? [zip, expectedDelta] : [zip, oldZip, `${zip}.blockmap`, `${oldZip}.blockmap`]
  if (!allowed.includes(name)) { res.writeHead(404); res.end(); return }
  const file = path.join(artifacts, name), size = fs.statSync(file).size
  const ranges = req.headers.range?.startsWith('bytes=') ? req.headers.range.slice(6).split(',').map(part => {
    const [start, end] = part.trim().split('-').map(Number)
    return { start, end: Math.min(Number.isFinite(end) ? end : size - 1, size - 1) }
  }) : []
  requests.push({ name, at: Date.now(), range: req.headers.range ?? null, bytes: ranges.length ? ranges.reduce((sum, r) => sum + r.end - r.start + 1, 0) : size })
  if (ranges.some(r => !Number.isSafeInteger(r.start) || r.start < 0 || r.end < r.start)) { res.writeHead(416); res.end(); return }
  if (ranges.length > 1) {
    const boundary = 'vestry-e2e-range'
    const prefixes = ranges.map(r => Buffer.from(`--${boundary}\r\nContent-Type: application/octet-stream\r\nContent-Range: bytes ${r.start}-${r.end}/${size}\r\n\r\n`))
    const suffix = Buffer.from(`--${boundary}--\r\n`)
    const total = prefixes.reduce((n, p, i) => n + p.length + ranges[i].end - ranges[i].start + 1 + 2, 0) + suffix.length
    res.writeHead(206, { 'Content-Type': `multipart/byteranges; boundary=${boundary}`, 'Content-Length': total, 'Accept-Ranges': 'bytes' })
    for (let i = 0; i < ranges.length; i++) {
      res.write(prefixes[i])
      const stream = fs.createReadStream(file, ranges[i])
      await new Promise((resolve, reject) => { stream.once('error', reject); stream.once('end', resolve); stream.pipe(res, { end: false }) })
      res.write('\r\n')
    }
    res.end(suffix)
  } else {
    const range = ranges[0]
    res.writeHead(range ? 206 : 200, { 'Content-Length': range ? range.end - range.start + 1 : size,
      'Content-Type': 'application/octet-stream', 'Accept-Ranges': 'bytes',
      ...(range ? { 'Content-Range': `bytes ${range.start}-${range.end}/${size}` } : {}) })
    fs.createReadStream(file, range ?? {}).pipe(res)
  }
})
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
fs.writeFileSync(path.join(home, 'update-test.json'), JSON.stringify({ action, caFile: cert,
  appRepositoryUrl: `http://127.0.0.1:${server.address().port}/`, visible: false }), { mode: 0o600 })
// Sparkle downloads the signed candidate itself and never reads Squirrel's cache.
const cache = path.join(home, 'cache/updater')
if (!usesSparkle) {
  fs.mkdirSync(cache, { recursive: true })
  fs.copyFileSync(path.join(artifacts, oldZip), path.join(cache, 'update.zip'), fs.constants.COPYFILE_FICLONE)
  fs.copyFileSync(path.join(artifacts, `${oldZip}.blockmap`), path.join(cache, 'current.blockmap'))
}
const bundleId = execFileSync('plutil', ['-extract', 'CFBundleIdentifier', 'raw', '-o', '-', path.join(appPath, 'Contents/Info.plist')], { encoding: 'utf8' }).trim()
if (baseline === 'fixture' && !bundleId.startsWith('com.vestry.upgradeprobe.')) throw new Error('Use an isolated upgrade-probe bundle identifier')
if (baseline === 'published' && bundleId !== 'com.vestry.desktop') throw new Error('Published baseline must retain the production bundle identifier')
execFileSync('codesign', ['--verify', '--deep', '--strict', appPath], { stdio: 'pipe' })
const oldAsarDigest = crypto.createHash('sha256').update(fs.readFileSync(path.join(appPath, 'Contents/Resources/app.asar'))).digest('hex')
const updateLog = path.join(home, 'logs/vestry-updates.log')
const logOffset = fs.existsSync(updateLog) ? fs.statSync(updateLog).size : 0
const readUpdateLog = () => fs.existsSync(updateLog) ? fs.readFileSync(updateLog).subarray(logOffset).toString('utf8') : ''
const executable = execFileSync('plutil', ['-extract', 'CFBundleExecutable', 'raw', '-o', '-', path.join(appPath, 'Contents/Info.plist')], { encoding: 'utf8' }).trim()
// launchd must open ShipIt's stdout/stderr before starting it. Relocating its
// home to the external data volume prevents that (EPERM), so keep native helper
// state beside the isolated app while Vestry's ledger remains in `home`.
const nativeHome = path.join(path.dirname(appPath), '.native-home')
fs.mkdirSync(nativeHome, { recursive: true, mode: 0o700 })
const fd = fs.openSync(path.join(probe, 'full-electron.log'), 'a')
const env = { ...process.env, CFFIXED_USER_HOME: nativeHome, ...(process.env.UPDATE_E2E_API_TOKEN ? { VESTRY_API_TOKEN: apiToken } : {}), CI: 'true', VESTRY_DESKTOP_HEADLESS: '1', VESTRY_DESKTOP_DATA_HOME: home, VESTRY_DESKTOP_UPDATE_E2E: '1' }
// Credentials authorize only the test client, not the application or its children.
delete env.SMOKE_ACCESS_TOKEN
delete env.SMOKE_PASSWORD
let child = spawn(path.join(appPath, 'Contents/MacOS', executable), [], { env, stdio: ['ignore', fd, fd] })
fs.closeSync(fd)
let url
async function ready() {
  try {
    url = `http://127.0.0.1:${JSON.parse(fs.readFileSync(path.join(home, 'renderer-origin.json'))).apiPort}`
    const r = await fetch(`${url}/ready`, { signal: AbortSignal.timeout(2000) }); return r.ok ? r.json() : null
  } catch { return null }
}
async function until(predicate, label, ms = 120_000) {
  const deadline = Date.now() + ms
  while (Date.now() < deadline) {
    if (await predicate()) return
    await delay(300)
  }
  throw new Error(`Timed out: ${label}`)
}
async function api(route, body) {
  const token = fs.readFileSync(path.join(home, 'desktop_startup_token'), 'utf8').trim()
  const r = await fetch(`${url}${route}`, { method: body ? 'POST' : 'GET', headers: { Cookie: `vestry_desktop_startup=${token}`,
    Authorization: `Bearer ${apiToken}`,
    'X-Vestry-User': '1', 'Content-Type': 'application/json' }, ...(body ? { body: JSON.stringify(body) } : {}) })
  if (!r.ok) throw new Error(`API ${route}: ${r.status} ${await r.text()}`)
  return r.json()
}
const report = { action, baseline, oldVersion, newVersion, oldAsarDigest,
  applicationLocation: internalApp ? 'internal' : 'external',
  kind: baseline === 'published' ? 'unmodified signed published baseline to signed candidate' : 'real native updater with isolated test signing',
  engine: usesSparkle ? 'sparkle' : 'squirrel',
  appPath, home, checks: [] }
const startedAt = Date.now()
try {
  await waitForBaseline({ ready, version: oldVersion, child, logFile: path.join(home, 'logs/vestry-backend.log') })
  report.initialBootSeconds = (Date.now() - startedAt) / 1000
  await api('/accounts/', { name: `Full updater canary ${crypto.randomUUID()}`, account_type: 'asset', currency_code: 'HKD', opening_balance: '234.56' })
  const before = await api('/accounts/')
  report.accountsBefore = before
  const upload = path.join(home, 'uploads/full-update-canary.txt'); fs.mkdirSync(path.dirname(upload), { recursive: true }); fs.writeFileSync(upload, 'preserved through native app upgrade')
  allowManifest()
  console.log(JSON.stringify({ event: 'await_background_staging', appVersion: oldVersion, home, appPath, cache }))
  await until(() => readUpdateLog().includes('"to":"ready"'), 'native staging without user interaction')
  const readyAt = Date.now()
  report.checks.push('background download and native staging completed without confirmation')
  if (action === 'quit') {
    await until(() => child.exitCode !== null, 'normal application exit')
    report.exitSecondsAfterReady = (Date.now() - readyAt) / 1000
    await until(() => {
      // Squirrel temporarily removes the old bundle while replacing it across volumes.
      // A missing Info.plist during that swap is pending installation, not a failure.
      try {
        return execFileSync('plutil', ['-extract', 'CFBundleShortVersionString', 'raw', '-o', '-', path.join(appPath, 'Contents/Info.plist')], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim() === newVersion
      } catch { return false }
    }, 'installed bundle after normal quit')
    child = spawn(path.join(appPath, 'Contents/MacOS', executable), [], { env, stdio: 'ignore' })
  }
  await until(async () => (await ready())?.desktop_build_id === newVersion, 'native update installation and restart', 180_000)
  report.healthySecondsAfterReady = (Date.now() - readyAt) / 1000
  report.checks.push('native updater installed and launched the new app version')
  const after = await api('/accounts/')
  report.accountsAfter = after
  deepStrictEqual(after, upgradeLedgerSnapshot(before), 'Ledger changed through full update')
  report.checks.push('authenticated ledger data preserved through full update')
  if (fs.readFileSync(upload, 'utf8') !== 'preserved through native app upgrade') throw new Error('Upload changed through full update')
  report.checks.push('upload bytes preserved through full update')
  if (usesSparkle) {
    const expectedAsset = expectedDelta ?? zip
    const transferredBytes = requests.reduce((total, request) => total + request.bytes, 0)
    if (!requests.some(r => r.name === expectedAsset) || requests.some(r => r.name !== expectedAsset)) {
      throw new Error(`Sparkle did not install the advertised update ${expectedAsset}`)
    }
    report.download = { asset: expectedAsset, fullBytes: length, transferredBytes, sizeRatio: length / transferredBytes }
    report.checks.push('Sparkle installed the advertised signed update and preserved the ledger')
  } else {
    const downloaded = fs.readFileSync(path.join(cache, 'update.zip'))
    if (crypto.createHash('sha512').update(downloaded).digest('base64') !== sha512) throw new Error('Downloaded ZIP checksum mismatch')
    report.checks.push('real downloaded ZIP reconstructed with the expected SHA-512')
    const rangedBytes = requests.filter(r => r.name === zip && r.range).reduce((n, r) => n + r.bytes, 0)
    if (!rangedBytes || requests.some(r => r.name === zip && !r.range)) throw new Error('Updater did not complete a differential download')
    report.checks.push('legacy updater used HTTP byte ranges without a full ZIP fallback')
    report.download = { fullBytes: length, rangedBytes, savingsPercent: Math.round((1 - rangedBytes / length) * 1000) / 10 }
  }
  report.upgradeSecondsFromFirstAssetRequest = (Date.now() - requests[0].at) / 1000
  // The exact new build's /ready response and authenticated ledger read above
  // establish health. The optional quit-time diagnostic receipt can be absent.
  report.healthyBootReceiptObserved = readUpdateLog().includes('installed-and-healthy')
  report.transitions = readUpdateLog().trim().split('\n').map(line => JSON.parse(line))
  execFileSync('codesign', ['--verify', '--deep', '--strict', appPath], { stdio: 'pipe' })
  report.checks.push('installed application signature remains valid after startup')
  report.status = 'passed'
} catch (error) { report.status = 'failed'; report.error = String(error); process.exitCode = 1 }
finally {
  allowManifest()
  // A successful native restart is launched by Squirrel rather than this child.
  // The caller stops that exact isolated application after examining the result.
  if (child.exitCode === null && child.signalCode === null) {
    child.kill('SIGTERM')
    const deadline = Date.now() + 15_000
    while (child.exitCode === null && child.signalCode === null && Date.now() < deadline) await delay(100)
    if (child.exitCode === null && child.signalCode === null) child.kill('SIGKILL')
  }
  if (report.status === 'failed') {
    try { execFileSync('launchctl', ['remove', `${bundleId}.ShipIt`], { stdio: 'ignore' }) } catch {}
  }
  server.closeAllConnections(); await new Promise(resolve => server.close(resolve))
  report.requests = requests
  report.manifestRequests = manifestRequests
  fs.writeFileSync(path.join(probe, 'full-update-report.json'), JSON.stringify(report, null, 2))
  console.log(JSON.stringify({ status: report.status, report: path.join(probe, 'full-update-report.json'), checks: report.checks, download: report.download, error: report.error }))
}
