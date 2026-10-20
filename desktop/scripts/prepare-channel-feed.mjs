import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/** Keep old version-tag manifests intact; new generic feeds point to immutable artifacts. */
export function prepareChannelFeed(manifest, repository, tag) {
  if (!/^[\w.-]+\/[\w.-]+$/.test(repository) || !/^v\d+\.\d+\.\d+(?:[-+][\w.-]+)?$/.test(tag)) throw new Error('Invalid release identity')
  const version = /^version:\s*(.+)$/m.exec(manifest)?.[1].trim().replace(/^['"]|['"]$/g, '')
  if (version !== tag.slice(1)) throw new Error('Manifest version does not match release tag')
  let urls = 0
  const result = manifest.replace(/^(\s*(?:-\s+)?(?:url|path):\s*)(.+)$/gm, (_line, prefix, raw) => {
    const name = raw.trim().replace(/^['"]|['"]$/g, '')
    if (!/^[\w.+-]+\.(?:zip|dmg)$/.test(name) || path.basename(name) !== name) throw new Error('Expected a release-local artifact')
    urls++
    return `${prefix}https://github.com/${repository}/releases/download/${tag}/${encodeURIComponent(name)}`
  })
  if (!urls) throw new Error('No update artifact in manifest')
  return result
}
if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  const [input, output, repository, tag] = process.argv.slice(2)
  fs.mkdirSync(path.dirname(output), { recursive: true })
  fs.writeFileSync(output, prepareChannelFeed(fs.readFileSync(input, 'utf8'), repository, tag))
}
