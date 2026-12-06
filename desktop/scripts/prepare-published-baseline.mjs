// Resolve the baseline from the public channel before the signing and packaging work.
import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { pathToFileURL } from 'node:url'
import { fetchPublishedZip } from './fetch-published-zip.mjs'

const require = createRequire(import.meta.url)
const { load } = require('js-yaml')
const { valid, gt } = require('semver')

export async function preparePublishedBaseline(version, probe, explicitBaseline) {
  const releaseRoot = process.env.VESTRY_RELEASE_ROOT
  if (!releaseRoot || !valid(version) || !probe) throw new Error('Expected release version and external probe directory')
  fs.mkdirSync(probe, { recursive: true, mode: 0o700 })
  if (!fs.realpathSync(probe).startsWith(fs.realpathSync(releaseRoot) + path.sep)) throw new Error('Baseline probe must remain under the external release root')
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
  const oldEntry = published.files?.find(file => path.basename(file.url) === oldZip)
  if (!oldEntry) throw new Error('Published baseline manifest has no ZIP entry')
  const artifacts = path.join(probe, 'artifacts')
  fs.mkdirSync(artifacts, { recursive: true })
  const cache = path.join(releaseRoot, 'cache', 'upgrade-baselines')
  const previousArchive = path.join(cache, channel + '.zip')
  const publishedCache = await fetchPublishedZip(`${releases}/v${oldVersion}/${oldZip}`, path.join(artifacts, oldZip),
    cache, oldEntry, previousArchive)
  const baseline = { oldVersion, oldZip, oldEntry, artifacts, releases, manifestUrl, publishedCache, previousArchive }
  fs.writeFileSync(path.join(probe, 'baseline.json'), JSON.stringify(baseline))
  return baseline
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const { oldVersion } = await preparePublishedBaseline(...process.argv.slice(2))
  console.log(`Verified published baseline ${oldVersion} for the upgrade drill`)
}
