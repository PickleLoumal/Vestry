// Release gate: install the unchanged previously published ZIP, then let its
// production updater install the exact candidate ZIP before channel publication.
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import crypto from 'node:crypto'
import { execFileSync, spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { load } = require('js-yaml')
const { valid, gt } = require('semver')
const [candidateDirectory, version, probeDirectory, explicitBaseline] = process.argv.slice(2)
const releaseRoot = process.env.VESTRY_RELEASE_ROOT
if (!releaseRoot || !probeDirectory || !candidateDirectory || !valid(version)) throw new Error('Expected candidate directory, version and external probe directory; set VESTRY_RELEASE_ROOT')
const probe = path.resolve(probeDirectory)
// macOS sockaddr_un.sun_path has room for only 104 bytes including the NUL.
if (Buffer.byteLength(path.join(probe, 'home', 'backend.sock')) >= 104) throw new Error('Choose a shorter external probe path for the backend Unix socket')
fs.mkdirSync(probe, { recursive: true, mode: 0o700 })
if (!fs.realpathSync(probe).startsWith(fs.realpathSync(releaseRoot) + path.sep)) throw new Error('Upgrade probe must remain under the external release root')
if (execFileSync('ps', ['-axo', 'args='], { encoding: 'utf8' }).split('\n').some(line => /\/Contents\/MacOS\/Vestry(?:\s|$)/.test(line))) {
  throw new Error('Close other packaged Vestry processes before running the published-app drill')
}
const channel = process.env.RELEASE_CHANNEL ?? 'beta'
if (!['beta', 'stable'].includes(channel)) throw new Error('Unsupported channel')
if (explicitBaseline && !valid(explicitBaseline)) throw new Error('Invalid baseline version')
const manifestName = channel === 'stable' ? 'latest-mac.yml' : 'beta-mac.yml'
const releases = 'https://github.com/PickleLoumal/Vestry-Releases/releases/download'
const manifestUrl = `${releases}/${explicitBaseline ? `v${explicitBaseline}` : `channel-${channel}`}/${manifestName}`
const published = load(execFileSync('curl', ['-fsSL', '--retry', '3', '--max-time', '60', manifestUrl], { encoding: 'utf8' }))
if (!valid(published.version) || !gt(version, published.version)) throw new Error('Candidate must be newer than the published baseline')
const oldVersion = published.version
if (explicitBaseline && oldVersion !== explicitBaseline) throw new Error('Published manifest version differs from requested baseline')
const oldZip = `Vestry-${oldVersion}-arm64.zip`
const zip = `Vestry-${version}-arm64.zip`
const oldEntry = published.files?.find(file => path.basename(file.url) === oldZip)
if (!oldEntry?.sha512 || !Number.isSafeInteger(oldEntry.size)) throw new Error('Published baseline has no ZIP integrity metadata')
const artifacts = path.join(probe, 'artifacts')
fs.mkdirSync(artifacts, { recursive: true })
const digest = async file => {
  const hash = crypto.createHash('sha512')
  for await (const chunk of fs.createReadStream(file)) hash.update(chunk)
  return hash.digest('base64')
}
for (const name of [oldZip, `${oldZip}.blockmap`]) {
  const file = path.join(artifacts, name)
  if (!fs.existsSync(file)) execFileSync('curl', ['-fSL', '--retry', '3', '--max-time', '900', '-o', file, `${releases}/v${oldVersion}/${name}`], { stdio: 'inherit' })
}
if (fs.statSync(path.join(artifacts, oldZip)).size !== oldEntry.size || await digest(path.join(artifacts, oldZip)) !== oldEntry.sha512) throw new Error('Published baseline ZIP does not match its manifest')
for (const name of [zip, `${zip}.blockmap`, 'appcast.xml']) fs.copyFileSync(path.join(candidateDirectory, name), path.join(artifacts, name), fs.constants.COPYFILE_FICLONE)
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
  candidate: { version, zipSha512: await digest(path.join(artifacts, zip)) } }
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
console.log(`Published upgrade verified: ${oldVersion} -> ${version}; report: ${probe}/full-update-report.json`)
