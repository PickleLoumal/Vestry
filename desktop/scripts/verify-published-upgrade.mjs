// Release gate: install the unchanged previously published ZIP, then let its
// production updater install the exact candidate ZIP before channel publication.
import { preparePublishedBaseline } from './prepare-published-baseline.mjs'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { archiveDigest } from './fetch-published-zip.mjs'
import { execFileSync, spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const [candidateDirectory, version, probeDirectory, explicitBaseline] = process.argv.slice(2)
const releaseRoot = process.env.VESTRY_RELEASE_ROOT
if (!releaseRoot || !probeDirectory || !candidateDirectory || !version) throw new Error('Expected candidate directory, version and external probe directory; set VESTRY_RELEASE_ROOT')
const probe = path.resolve(probeDirectory)
// macOS sockaddr_un.sun_path has room for only 104 bytes including the NUL.
if (Buffer.byteLength(path.join(probe, 'home', 'backend.sock')) >= 104) throw new Error('Choose a shorter external probe path for the backend Unix socket')
if (execFileSync('ps', ['-axo', 'args='], { encoding: 'utf8' }).split('\n').some(line => /\/Contents\/MacOS\/Vestry(?:\s|$)/.test(line))) {
  throw new Error('Close other packaged Vestry processes before running the published-app drill')
}
const receipt = path.join(probe, 'baseline.json')
const { oldVersion, oldZip, oldEntry, artifacts, releases, manifestUrl, publishedCache, previousArchive } =
  fs.existsSync(receipt) && !explicitBaseline
    ? JSON.parse(fs.readFileSync(receipt, 'utf8'))
    : await preparePublishedBaseline(version, probe, explicitBaseline)
const zip = `Vestry-${version}-arm64.zip`
const deltas = fs.readdirSync(candidateDirectory).filter(name => name.endsWith('.delta'))
for (const name of [zip, 'appcast.xml', ...deltas]) fs.copyFileSync(path.join(candidateDirectory, name), path.join(artifacts, name), fs.constants.COPYFILE_FICLONE)
const internalInstall = process.env.VESTRY_UPGRADE_INTERNAL_INSTALL === 'true'
let applications
if (internalInstall) {
  const parent = path.join(os.homedir(), 'Applications')
  fs.mkdirSync(parent, { recursive: true })
  if (fs.statSync(parent).dev !== fs.statSync(os.tmpdir()).dev) throw new Error('Internal upgrade installation must share the system temporary volume')
  applications = fs.mkdtempSync(path.join(parent, '.vestry-upgrade-'))
  fs.chmodSync(applications, 0o700)
} else {
  applications = path.join(probe, 'Applications')
  if (fs.existsSync(applications)) throw new Error('Use a fresh Applications directory for each upgrade drill')
  fs.mkdirSync(applications)
}
fs.writeFileSync(path.join(probe, 'upgrade-installation.json'), JSON.stringify({ applications, internalInstall, cleaned: false }, null, 2))
execFileSync('ditto', ['-x', '-k', path.join(artifacts, oldZip), applications], { stdio: 'inherit' })
const app = path.join(applications, 'Vestry.app')
if (!fs.existsSync(path.join(app, 'Contents/Frameworks/Sparkle.framework'))) {
  const oldMap = oldZip + '.blockmap'
  execFileSync('curl', ['-fsSL', '--retry', '3', '--max-time', '90', '-o', path.join(artifacts, oldMap),
    `${releases}/v${oldVersion}/${oldMap}`], { stdio: 'inherit' })
  fs.copyFileSync(path.join(candidateDirectory, zip + '.blockmap'), path.join(artifacts, zip + '.blockmap'))
}
// e2e-full-update verifies the baseline signature immediately before launch.
execFileSync('xcrun', ['stapler', 'validate', app], { stdio: 'inherit' })
const installedVersion = execFileSync('plutil', ['-extract', 'CFBundleShortVersionString', 'raw', '-o', '-', path.join(app, 'Contents/Info.plist')], { encoding: 'utf8' }).trim()
if (installedVersion !== oldVersion) throw new Error('Baseline bundle version does not match published metadata')
let accessToken = process.env.SMOKE_ACCESS_TOKEN
if (!accessToken) {
  for (const key of ['SMOKE_EMAIL', 'SMOKE_PASSWORD', 'SMOKE_SUPABASE_URL', 'SMOKE_SUPABASE_KEY']) {
    if (!process.env[key]) throw new Error(`Missing ${key} for authenticated upgrade validation`)
  }
  const response = await fetch(`${process.env.SMOKE_SUPABASE_URL}/auth/v1/token?grant_type=password`, {
    method: 'POST', headers: { apikey: process.env.SMOKE_SUPABASE_KEY, 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: process.env.SMOKE_EMAIL, password: process.env.SMOKE_PASSWORD }), signal: AbortSignal.timeout(30_000),
  })
  if (!response.ok) throw new Error(`Upgrade smoke authentication failed: ${response.status}`)
  accessToken = (await response.json()).access_token
  if (!accessToken) throw new Error('Upgrade smoke authentication returned no token')
}
const provenance = { baseline: { version: oldVersion, manifestUrl, zipSha512: oldEntry.sha512 },
  candidate: { version, zipSha512: await archiveDigest(path.join(artifacts, zip)) } }
fs.writeFileSync(path.join(probe, 'upgrade-provenance.json'), JSON.stringify(provenance, null, 2))
const script = fileURLToPath(new URL('./e2e-full-update.mjs', import.meta.url))
const child = spawn(process.execPath, [script, app, artifacts, path.join(probe, 'home'), probe, oldVersion, version, 'quit', 'published'], {
  env: { ...process.env, SMOKE_ACCESS_TOKEN: accessToken,
    VESTRY_UPGRADE_APPLICATIONS: internalInstall ? applications : '' }, stdio: 'inherit',
})
const code = await new Promise((resolve, reject) => { child.once('error', reject); child.once('exit', (code, signal) => resolve(signal ? 1 : code)) })
if (code !== 0) throw new Error(`Published upgrade drill failed (${code}); preserve ${probe} for diagnosis`)
const report = JSON.parse(fs.readFileSync(path.join(probe, 'full-update-report.json'), 'utf8'))
if (report.status !== 'passed' || report.baseline !== 'published' || report.oldVersion !== oldVersion || report.newVersion !== version) throw new Error('Upgrade report did not prove the requested published baseline transition')
if (internalInstall) {
  fs.rmSync(applications, { recursive: true })
  fs.writeFileSync(path.join(probe, 'upgrade-installation.json'), JSON.stringify({ applications, internalInstall, cleaned: true }, null, 2))
}
// This cache is an optimization. The next run still authenticates its bytes
// against the published channel manifest, even if publication was interrupted.
try {
  const temporary = previousArchive + '.' + process.pid
  fs.copyFileSync(path.join(artifacts, zip), temporary, fs.constants.COPYFILE_FICLONE)
  fs.renameSync(temporary, previousArchive)
} catch (error) {
  console.warn('Could not cache the next release baseline:', error.message)
}
fs.rmSync(publishedCache, { recursive: true, force: true })
console.log(`Published upgrade verified: ${oldVersion} -> ${version}; report: ${probe}/full-update-report.json`)
