// Real packaged Electron + embedded PostgreSQL + HTTPS/TUF update drill.
// Run against an isolated test app built with businessUpdates enabled and
// Supabase disabled; never point this drill at a user's installed application.
import fs from 'node:fs'
import path from 'node:path'
import https from 'node:https'
import crypto from 'node:crypto'
import { spawn, execFileSync } from 'node:child_process'
import { setTimeout as delay } from 'node:timers/promises'
import { gzipSync } from 'node:zlib'
import { businessPath, publishMetadata } from './business-updates.mjs'

const [appPath, keyDir, workRoot] = process.argv.slice(2)
if (process.platform !== 'darwin' || !appPath || !keyDir || !workRoot) throw new Error('Expected isolated macOS app, signing key directory, and external work root')
if (!path.resolve(appPath).startsWith(path.resolve(workRoot) + path.sep)) throw new Error('Test app must be inside the isolated work root')
const work = fs.mkdtempSync(path.join(workRoot, 'business-drill-'))
const home = path.join(work, 'home'), repository = path.join(work, 'repository')
fs.mkdirSync(home, { recursive: true, mode: 0o700 })
const resources = path.join(appPath, 'Contents/Resources'), backend = path.join(resources, 'backend')
const contract = JSON.parse(fs.readFileSync(path.join(backend, 'business-update-contract.json')))
const rootFile = path.join(backend, 'business-update-root.json')
const config = JSON.parse(fs.readFileSync(path.join(resources, 'app-config.json')))
if (config.supabaseUrl || config.sentry?.enabled || !config.businessUpdates?.enabled) throw new Error('Drill requires the isolated auth/telemetry test configuration')
const cert = path.join(home, 'fixture.crt'), key = path.join(home, 'fixture.key')
execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', key, '-out', cert,
  '-subj', '/CN=localhost', '-days', '1', '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1'], { stdio: 'ignore' })
const requests = []
const server = https.createServer({ cert: fs.readFileSync(cert), key: fs.readFileSync(key) }, (req, res) => {
  const name = path.basename(new URL(req.url, 'https://localhost').pathname)
  requests.push({ name, at: Date.now() })
  if (!/^(timestamp\.json|[0-9]+\.(root|snapshot|targets)\.json|[a-f0-9]{64}\.business\.json\.gz)$/.test(name)) { res.writeHead(404); res.end(); return }
  const file = path.join(repository, name)
  if (!fs.existsSync(file)) { res.writeHead(404); res.end(); return }
  res.end(fs.readFileSync(file))
})
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
fs.writeFileSync(path.join(home, 'update-test.json'), JSON.stringify({ repositoryUrl: `https://127.0.0.1:${server.address().port}/`, caFile: cert }), { mode: 0o600 })
const files = {}
function collect(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const file = path.join(directory, entry.name)
    if (entry.isDirectory()) collect(file)
    else {
      const name = path.relative(backend, file).split(path.sep).join('/')
      if (businessPath(name)) files[name] = fs.readFileSync(file, 'utf8')
    }
  }
}
collect(path.join(backend, 'vestry'))
let sequence = 0
function publish(snapshot, sourceSha = contract.baseSha) {
  const packed = gzipSync(Buffer.from(JSON.stringify({ ...contract, sourceSha, files: snapshot })), { level: 9 })
  const id = publishMetadata(repository, rootFile, keyDir, packed, contract.appVersion, sourceSha, ++sequence)
  return { id, bytes: packed.length, at: Date.now() }
}
publish(files)
const executable = execFileSync('plutil', ['-extract', 'CFBundleExecutable', 'raw', '-o', '-', path.join(appPath, 'Contents/Info.plist')], { encoding: 'utf8' }).trim()
let child = null, logFd = null
const env = { ...process.env, CI: 'true', VESTRY_DESKTOP_HEADLESS: '1', VESTRY_DESKTOP_UPDATE_E2E: '1',
  VESTRY_DESKTOP_DATA_HOME: home, VESTRY_API_TOKEN: 'fc062aa1-2cc9-46e1-b2a2-0e420df25d9c',
  SUPABASE_URL: '', SENTRY_DSN: '', VESTRY_DESKTOP_DEV: '', VESTRY_DESKTOP_API_PORT: '39333' }
let url = null
function launch() {
  logFd = fs.openSync(path.join(work, 'electron.log'), 'a')
  child = spawn(path.join(appPath, 'Contents/MacOS', executable), [], { env, stdio: ['ignore', logFd, logFd] })
  fs.closeSync(logFd); logFd = null
}
async function stop() {
  if (!child || child.exitCode !== null) return
  child.kill('SIGTERM')
  for (let i = 0; i < 60 && child.exitCode === null; i++) await delay(500)
  if (child.exitCode === null) child.kill('SIGKILL')
  child = null
}
async function until(predicate, label, milliseconds = 120_000) {
  const deadline = Date.now() + milliseconds
  while (Date.now() < deadline) {
    if (await predicate()) return
    if (child && child.exitCode !== null) throw new Error(`Electron exited ${child.exitCode} while ${label}`)
    await delay(250)
  }
  throw new Error(`Timed out: ${label}`)
}
async function ready() {
  try {
    if (!url) {
      const origin = JSON.parse(fs.readFileSync(path.join(home, 'renderer-origin.json')))
      url = `http://127.0.0.1:${origin.apiPort}`
    }
    const response = await fetch(`${url}/ready`, { signal: AbortSignal.timeout(2000) })
    return response.ok ? response.json() : null
  } catch { return null }
}
async function api(route, body) {
  const token = fs.readFileSync(path.join(home, 'desktop_startup_token'), 'utf8').trim()
  const response = await fetch(`${url}${route}`, { method: body ? 'POST' : 'GET',
    headers: { Cookie: `vestry_desktop_startup=${token}`, Authorization: `Bearer ${env.VESTRY_API_TOKEN}`, 'Content-Type': 'application/json' },
    ...(body ? { body: JSON.stringify(body) } : {}), signal: AbortSignal.timeout(60_000) })
  const value = await response.json()
  if (!response.ok) throw new Error(`API ${route} returned ${response.status}: ${JSON.stringify(value)}`)
  return value
}
const report = { kind: 'real packaged Electron/Python/PostgreSQL/TUF drill', appVersion: contract.appVersion, home, checks: [], timings: {} }
const check = (name, condition) => { if (!condition) throw new Error(`Check failed: ${name}`); report.checks.push(name) }
try {
  const start = Date.now()
  launch()
  await until(async () => !!await ready(), 'initial packaged startup')
  report.timings.initialBootSeconds = (Date.now() - start) / 1000
  const created = await api('/accounts/', { name: 'Update E2E canary', account_type: 'asset', currency_code: 'HKD', opening_balance: '123.45' })
  const accountId = created.account?.id ?? created.id
  check('real ledger account created through authenticated API', !!accountId)
  const upload = path.join(home, 'uploads/update-canary.txt')
  fs.mkdirSync(path.dirname(upload), { recursive: true }); fs.writeFileSync(upload, 'exact upload bytes preserved')
  const list = async () => JSON.stringify(await api('/accounts/'))
  const before = await list()
  const good = { ...files }
  good['vestry/presentation/routers/health.py'] = good['vestry/presentation/routers/health.py'].replaceAll(
    '"business_bundle": os.environ.get("VESTRY_BUSINESS_BUNDLE_ID", "bundled"),',
    '"business_bundle": os.environ.get("VESTRY_BUSINESS_BUNDLE_ID", "bundled"), "business_update_e2e": "good",')
  const hold = api('/_update_e2e/hold')
  await delay(150)
  const goodUpdate = publish(good, crypto.createHash('sha1').update(JSON.stringify(good)).digest('hex'))
  await until(async () => {
    const file = path.join(home, 'logs/vestry-business-updates.log')
    return fs.existsSync(file) && fs.readFileSync(file, 'utf8').includes('waiting_for_tasks')
  }, 'wait for real in-flight request')
  check('busy request prevents activation', (await ready())?.business_bundle === 'bundled')
  check('in-flight request completes instead of being cancelled', (await hold).completed === true)
  await until(async () => (await ready())?.business_update_e2e === 'good', 'activate verified business code')
  report.timings.goodActivationSecondsIncluding45SecondTask = (Date.now() - goodUpdate.at) / 1000
  report.timings.businessBytes = goodUpdate.bytes
  check('real Python readiness response executes new code', (await ready()).business_bundle === goodUpdate.id)
  check('ledger preserved through activation', await list() === before)
  check('upload preserved through activation', fs.readFileSync(upload, 'utf8') === 'exact upload bytes preserved')
  const bad = { ...good, 'vestry/presentation/app.py': `${good['vestry/presentation/app.py']}\nraise RuntimeError('E2E candidate startup failure')\n` }
  const failed = publish(bad, crypto.createHash('sha1').update(JSON.stringify(bad)).digest('hex'))
  await until(async () => {
    const state = path.join(home, 'business-updates', contract.appVersion, 'beta/selection.json')
    return fs.existsSync(state) && JSON.parse(fs.readFileSync(state)).rejected.includes(failed.id) && (await ready())?.business_bundle === goodUpdate.id
  }, 'recover from real candidate startup failure', 180_000)
  check('previous code restored after actual startup failure', (await ready()).business_update_e2e === 'good')
  check('ledger preserved through failure recovery', await list() === before)
  check('upload preserved through failure recovery', fs.readFileSync(upload, 'utf8') === 'exact upload bytes preserved')
  await stop()
  server.closeAllConnections(); await new Promise(resolve => server.close(resolve))
  launch()
  await until(async () => (await ready())?.business_bundle === goodUpdate.id, 'offline packaged restart')
  check('offline boot uses last verified package', (await ready()).business_update_e2e === 'good')
  check('ledger preserved across offline restart', await list() === before)
  report.status = 'passed'
} catch (error) {
  report.status = 'failed'; report.error = String(error)
  process.exitCode = 1
} finally {
  await stop()
  if (server.listening) { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)) }
  report.requests = requests
  fs.writeFileSync(path.join(work, 'report.json'), JSON.stringify(report, null, 2))
  console.log(JSON.stringify({ status: report.status, report: path.join(work, 'report.json'), checks: report.checks, timings: report.timings, error: report.error }))
}
