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
  // Apply the filter to each API page before crossing the subprocess boundary.
  const tags = execFileSync('gh', [
    'api', '--paginate', `repos/${repository}/releases?per_page=100`,
    '--jq', '.[] | select(.draft == false and (.tag_name | test("^business-(beta|stable)-")) and any(.assets[]; .name == "business.json.gz")) | .tag_name',
  ], { encoding: 'utf8' }).split('\n').filter(Boolean)
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-retired-feed-'))
  try {
    for (const tag of tags) {
      const dir = fs.mkdtempSync(path.join(root, 'release-'))
      execFileSync('gh', ['release', 'download', tag, '--repo', repository, '--pattern', 'business.json.gz', '--dir', dir], { stdio: 'pipe' })
      const included = assertIncludedPackage(fs.readFileSync(path.join(dir, 'business.json.gz')), sourceSha, (old, next) => {
        try { execFileSync('git', ['merge-base', '--is-ancestor', old, next], { stdio: 'pipe' }); return true } catch { return false }
      })
      console.log(`${tag}: included ${included}`)
    }
  } finally { fs.rmSync(root, { recursive: true, force: true }) }
}
