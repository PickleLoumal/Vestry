// A notarized app can produce different ZIP bytes each time it is packaged.
// Keep the verified release together across upload attempts, including the
// blockmap and signed Sparkle feed derived from those exact bytes.
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

async function digest(file) {
  const hash = createHash('sha256')
  for await (const chunk of fs.createReadStream(file)) hash.update(chunk)
  return 'sha256:' + hash.digest('hex')
}

export function packages(version, channel) {
  const base = 'Vestry-' + version + '-arm64'
  return [base + '.dmg', base + '.zip', base + '.zip.blockmap',
    channel === 'beta' ? 'beta-mac.yml' : 'latest-mac.yml']
}

export async function inventory(dir, names) {
  const files = new Map()
  for (const name of names) {
    const file = path.join(dir, name)
    const stat = fs.lstatSync(file)
    if (!stat.isFile() || !stat.size) throw new Error('Missing release data for ' + name)
    files.set(name, { size: stat.size, digest: await digest(file) })
  }
  return files
}

function copy(dir, destination, names) {
  for (const name of names) {
    fs.copyFileSync(path.join(dir, name), path.join(destination, name), fs.constants.COPYFILE_FICLONE)
  }
}

function verifyReceipt(cache, submissionId, files) {
  const saved = JSON.parse(fs.readFileSync(path.join(cache, 'receipt.json'), 'utf8'))
  if (saved.submissionId !== submissionId) throw new Error('Package cache belongs to another Apple submission')
  if (Object.keys(saved.files).length !== files.size) throw new Error('Incomplete package cache')
  for (const [name, file] of files) {
    if (file.digest !== saved.files[name]?.digest) throw new Error('Invalid cached package: ' + name)
  }
}

export function savePackages(dir, cache, submissionId, files) {
  if (fs.existsSync(cache)) return verifyReceipt(cache, submissionId, files)
  const stage = cache + '.tmp'
  fs.rmSync(stage, { recursive: true, force: true })
  fs.mkdirSync(stage, { mode: 0o700 })
  copy(dir, stage, files.keys())
  fs.writeFileSync(path.join(stage, 'receipt.json'), JSON.stringify({
    submissionId, files: Object.fromEntries(files),
  }))
  fs.renameSync(stage, cache)
}

export async function restorePackages(dir, cache, submissionId, names) {
  if (!fs.existsSync(cache)) return false
  verifyReceipt(cache, submissionId, await inventory(cache, names))
  copy(cache, dir, names)
  return true
}

export function planUploads(local, remote, draft) {
  const seen = new Set()
  const pending = new Set(local.keys())
  const remove = []
  for (const asset of remote) {
    const expected = local.get(asset.name)
    if (!expected || seen.has(asset.name)) throw new Error('Unexpected release asset: ' + asset.name)
    seen.add(asset.name)
    if (asset.state === 'uploaded' && asset.size === expected.size && asset.digest === expected.digest) {
      pending.delete(asset.name)
    } else {
      if (!draft || !['starter', 'uploaded'].includes(asset.state)) {
        throw new Error('Release asset mismatch: ' + asset.name)
      }
      remove.push(asset)
    }
  }
  if (!draft && pending.size) throw new Error('Missing release assets: ' + [...pending].join(', '))
  return { remove, upload: [...pending] }
}

function gh(...args) {
  return execFileSync('gh', args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }).trim()
}

export function publish({ repo, tag, beta, source, dir, notes, local }, run = gh) {
  const releases = 'repos/' + repo + '/releases'
  const title = 'Vestry ' + tag + (beta ? ' beta' : '')
  const list = (endpoint, filter) => run('api', '--paginate', endpoint + '?per_page=100',
    '--jq', '.[] | ' + filter + ' | @json').split('\n').filter(Boolean).map(line => JSON.parse(line))
  const matches = list(releases, 'select(.tag_name == ' + JSON.stringify(tag) + ') | {id,tag_name,prerelease,draft,published_at,body}')
  if (matches.length > 1) throw new Error('Ambiguous release ' + tag)
  const release = matches[0] ?? JSON.parse(run('api', releases, '-f', 'tag_name=' + tag,
    '-f', 'name=' + title, '-f', 'body=' + fs.readFileSync(notes, 'utf8'),
    '-F', 'draft=true', '-F', 'prerelease=' + beta))
  const endpoint = releases + '/' + release.id
  const checkOwner = r => {
    if (r.id !== release.id || typeof r.draft !== 'boolean' || (r.draft && r.published_at !== null) ||
        r.tag_name !== tag || r.prerelease !== beta || r.draft !== release.draft ||
        !r.body?.trimEnd().endsWith('Build provenance: `' + source + '`')) {
      throw new Error('Release source, channel or visibility changed for ' + tag)
    }
  }
  checkOwner(release)
  const assets = () => list(endpoint + '/assets', '{id,name,state,size,digest}')
  const checkDraft = () => checkOwner(JSON.parse(run('api', endpoint)))
  // A connection loss can leave only part of a batch on GitHub. Reconcile
  // once against the same draft without repeating packaging or the upgrade.
  for (let attempt = 0; attempt < 2; attempt++) {
    const plan = planUploads(local, assets(), release.draft)
    if (!release.draft) return
    for (const asset of plan.remove) {
      checkDraft()
      console.log('Replacing draft asset', asset.name, asset.state)
      run('api', '--method', 'DELETE', releases + '/assets/' + asset.id)
    }
    if (!plan.upload.length) break
    checkDraft()
    console.log('Uploading', plan.upload.join(', '))
    try {
      run('release', 'upload', tag, '--repo', repo, ...plan.upload.map(name => path.join(dir, name)))
      break
    } catch (error) {
      if (attempt) throw error
      checkDraft()
      console.warn('Upload interrupted. Checking which draft assets reached GitHub.')
    }
  }
  // Never expose a partial or mixed set, even if the upload command succeeded.
  checkDraft()
  planUploads(local, assets(), false)
  const published = JSON.parse(run('api', '--method', 'PATCH', endpoint, '-F', 'draft=false',
    '-f', 'make_latest=' + !beta, '-f', 'name=' + title, '-f', 'body=' + fs.readFileSync(notes, 'utf8')))
  if (published.id !== release.id || published.draft !== false) throw new Error('Release is still a draft')
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const { RELEASE_REPOSITORY: repo, RELEASE_VERSION: version, RELEASE_CHANNEL: channel,
    RELEASE_SOURCE_SHA: source, VESTRY_NOTARIZATION_STATE: statePath } = process.env
  const state = JSON.parse(fs.readFileSync(statePath, 'utf8'))
  if (state.status !== 'Accepted' || !state.stapled || !state.submissionId ||
      state.sourceSha !== source || state.releaseChannel !== channel) {
    throw new Error('Release requires the accepted submission for this source and channel')
  }
  const dir = 'desktop/release'
  const cache = statePath + '.packages'
  const names = packages(version, channel)
  const [action, notes] = process.argv.slice(2)
  const dirForDeltas = action === 'restore' && fs.existsSync(cache) ? cache : dir
  const deltas = fs.readdirSync(dirForDeltas).filter(name => name.endsWith('.delta'))
  names.push('appcast.xml', ...deltas)
  if (action === 'restore') {
    console.log(await restorePackages(dir, cache, state.submissionId, names))
  } else if (action === 'publish') {
    const local = await inventory(dir, names)
    savePackages(dir, cache, state.submissionId, local)
    publish({ repo, tag: 'v' + version, beta: channel === 'beta', source, dir, notes, local })
  } else throw new Error('Expected restore or publish')
}
