import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

function gh(...args) {
  // ENOENT, authentication, network and API failures must all stop publication.
  return execFileSync('gh', args, { maxBuffer: 32 * 1024 * 1024 })
}
function json(...args) { return JSON.parse(gh(...args).toString()) }
function inventory(repository) {
  return json('api', '--paginate', '--slurp', `repos/${repository}/releases?per_page=100`).flat()
}
function assets(repository, release) {
  return json('api', '--paginate', '--slurp', `repos/${repository}/releases/${release.id}/assets?per_page=100`).flat()
}
function bytes(repository, asset) {
  return gh('api', `repos/${repository}/releases/assets/${asset.id}`, '-H', 'Accept: application/octet-stream')
}
function digest(value) { return `sha256:${crypto.createHash('sha256').update(value).digest('hex')}` }
function matches(repository, asset, local) {
  return asset.digest?.startsWith('sha256:') ? asset.digest === digest(local) : bytes(repository, asset).equals(local)
}
function checkTimestamp(repository, asset, timestamp, version) {
  if (!asset) return false
  const old = bytes(repository, asset)
  const previousVersion = JSON.parse(old).signed.version
  if (!Number.isSafeInteger(previousVersion) || previousVersion < 1) throw new Error('Invalid published timestamp version')
  if (version < previousVersion || (version === previousVersion && !old.equals(timestamp))) {
    throw new Error('Timestamp version must increase; identical retries only')
  }
  return old.equals(timestamp)
}
export function hasBusinessAsset(repository, tag, name) {
  const release = inventory(repository).find(item => item.tag_name === tag)
  return Boolean(release && assets(repository, release).some(item => item.name === name))
}
export function publishBusinessRelease(repository, tag, output) {
  if (!/^business-(beta|stable)-\d+\.\d+\.\d+$/.test(tag)) throw new Error('Invalid business release tag')
  const local = new Map(fs.readdirSync(output).map(name => [name, fs.readFileSync(path.join(output, name))]))
  const timestamp = local.get('timestamp.json')
  if (!timestamp) throw new Error('Missing timestamp.json')
  const next = JSON.parse(timestamp).signed
  if (!Number.isSafeInteger(next.version) || next.version < 1) throw new Error('Invalid timestamp version')
  let release = inventory(repository).find(item => item.tag_name === tag)
  let existing = release ? assets(repository, release) : []
  checkTimestamp(repository, existing.find(item => item.name === 'timestamp.json'), timestamp, next.version)
  // Preflight every collision before making any release mutation.
  for (const [name, value] of local) {
    if (name === 'timestamp.json') continue
    const asset = existing.find(item => item.name === name)
    if (asset && !matches(repository, asset, value)) throw new Error(`Immutable asset differs: ${name}`)
  }
  if (!release) {
    gh('release', 'create', tag, '--repo', repository, '--title', `Business updates ${tag.slice(9)}`,
      '--notes', 'Signed Python business updates. Requires the corresponding desktop bootstrap version.', '--prerelease', '--latest=false')
    release = inventory(repository).find(item => item.tag_name === tag)
    if (!release) throw new Error('Created release was not found')
  }
  for (const [name] of local) {
    if (name !== 'timestamp.json' && !existing.some(item => item.name === name)) {
      gh('release', 'upload', tag, path.join(output, name), '--repo', repository)
    }
  }
  // Read back immutable uploads before exposing them through the mutable pointer.
  existing = assets(repository, release)
  for (const [name, value] of local) {
    if (name === 'timestamp.json') continue
    const asset = existing.find(item => item.name === name)
    if (!asset || !matches(repository, asset, value)) throw new Error(`Immutable upload not verified: ${name}`)
  }
  // Reject any newer publication observed after the immutable uploads.
  if (!checkTimestamp(repository, existing.find(item => item.name === 'timestamp.json'), timestamp, next.version)) {
    gh('release', 'upload', tag, path.join(output, 'timestamp.json'), '--repo', repository, '--clobber')
  }
  existing = assets(repository, release)
  const published = existing.find(item => item.name === 'timestamp.json')
  if (!published || !matches(repository, published, timestamp)) throw new Error('Timestamp upload not verified')
  // Eight days exceeds snapshot validity; never prune the currently referenced file.
  const currentSnapshot = `${next.meta['snapshot.json'].version}.snapshot.json`
  const cutoff = Date.now() - 8 * 86400000
  for (const asset of existing) {
    if (/^\d+\.snapshot\.json$/.test(asset.name) && asset.name !== currentSnapshot && Date.parse(asset.created_at) < cutoff) {
      gh('release', 'delete-asset', tag, asset.name, '--repo', repository, '--yes')
    }
  }
  console.log(`Verified publication: ${tag} timestamp=${next.version}`)
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [command, repository, tag, value] = process.argv.slice(2)
  if (command === 'exists') console.log(hasBusinessAsset(repository, tag, value))
  else if (command === 'publish') publishBusinessRelease(repository, tag, value)
  else throw new Error('Expected exists or publish, repository, tag, asset/output')
}
