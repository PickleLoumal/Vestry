// Release-time migration guard, not an update transport or runtime loader.
import { execFileSync } from 'node:child_process'
import { gunzipSync } from 'node:zlib'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export function assertIncludedPackage(bytes, sourceSha, isAncestor) {
  const pkg = JSON.parse(gunzipSync(bytes, { maxOutputLength: 32 * 1024 * 1024 }))
  if (!/^[0-9a-f]{40}$/.test(pkg.sourceSha ?? '')) throw new Error('Legacy business package has no valid source identity')
  if (!isAncestor(pkg.sourceSha, sourceSha)) throw new Error(`Released business source ${pkg.sourceSha} is not included in ${sourceSha}`)
  return pkg.sourceSha
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  const [repository, sourceSha] = process.argv.slice(2)
  if (!/^[\w.-]+\/[\w.-]+$/.test(repository ?? '') || !/^[0-9a-f]{40}$/.test(sourceSha ?? '')) throw new Error('Expected release repository and full source SHA')
  const releases = JSON.parse(execFileSync('gh', ['api', '--paginate', '--slurp', `repos/${repository}/releases?per_page=100`], { encoding: 'utf8' })).flat()
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-retired-feed-'))
  try {
    for (const release of releases.filter(r => !r.draft && /^business-(beta|stable)-/.test(r.tag_name))) {
      if (!release.assets.some(a => a.name === 'business.json.gz')) continue
      const dir = fs.mkdtempSync(path.join(root, 'release-'))
      execFileSync('gh', ['release', 'download', release.tag_name, '--repo', repository, '--pattern', 'business.json.gz', '--dir', dir], { stdio: 'pipe' })
      const included = assertIncludedPackage(fs.readFileSync(path.join(dir, 'business.json.gz')), sourceSha, (old, next) => {
        try { execFileSync('git', ['merge-base', '--is-ancestor', old, next], { stdio: 'pipe' }); return true } catch { return false }
      })
      console.log(`${release.tag_name}: included ${included}`)
    }
  } finally { fs.rmSync(root, { recursive: true, force: true }) }
}
