import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { gunzipSync } from 'node:zlib'
import { readChangelogRelease, renderReleaseNotes } from './render-changelog-release-notes.mjs'

function unquote(value) {
  const trimmed = value.trim()
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"')) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'"))
  ) {
    return trimmed.slice(1, -1)
  }
  return trimmed
}

function requiredMatch(text, pattern, label) {
  const match = text.match(pattern)
  if (!match) throw new Error(`Update manifest is missing ${label}`)
  return unquote(match[1])
}

function sha512Base64(file) {
  const digest = crypto.createHash('sha512')
  digest.update(fs.readFileSync(file))
  return digest.digest('base64')
}

export function prepareUpdateManifest(manifestFile, expectedVersion, stagingPercentage, releaseNotes) {
  if (!Number.isInteger(stagingPercentage) || stagingPercentage < 1 || stagingPercentage > 100) {
    throw new Error('Staging percentage must be an integer between 1 and 100')
  }
  let manifest = fs.readFileSync(manifestFile, 'utf8')
  const version = requiredMatch(manifest, /^version:\s*(.+)$/m, 'version')
  const artifactName = requiredMatch(manifest, /^\s*-\s+url:\s*(.+)$/m, 'artifact URL')
  const expectedSha512 = requiredMatch(manifest, /^\s+sha512:\s*(.+)$/m, 'artifact SHA-512')
  if (version !== expectedVersion) {
    throw new Error(`Update manifest version ${version} does not match ${expectedVersion}`)
  }
  if (path.basename(artifactName) !== artifactName) {
    throw new Error('Update manifest artifact URL must be a release-local filename')
  }
  const artifact = path.join(path.dirname(manifestFile), artifactName)
  if (!fs.existsSync(artifact)) {
    throw new Error(`Update artifact does not exist: ${artifactName}`)
  }
  const actualSha512 = sha512Base64(artifact)
  if (actualSha512 !== expectedSha512) {
    throw new Error(`Update artifact checksum does not match: ${artifactName}`)
  }
  // Native ZIP differential updates require this companion asset. The final
  // downloaded ZIP is still independently checked against the SHA-512 above.
  const blockmapFile = `${artifact}.blockmap`
  if (fs.existsSync(blockmapFile)) {
    const blockmap = JSON.parse(gunzipSync(fs.readFileSync(blockmapFile)))
    if (blockmap.version !== '2' || !Array.isArray(blockmap.files) || blockmap.files.length !== 1 ||
        blockmap.files[0].offset !== 0 ||
        blockmap.files[0].sizes.reduce((sum, size) => sum + size, 0) !== fs.statSync(artifact).size ||
        blockmap.files[0].checksums.length !== blockmap.files[0].sizes.length) {
      throw new Error('ZIP blockmap does not match the complete update artifact')
    }
  }

  manifest = manifest.replace(/^stagingPercentage:\s*.*(?:\r?\n)?/m, '')
  manifest = `${manifest.trimEnd()}\nstagingPercentage: ${stagingPercentage}\n`
  if (releaseNotes !== undefined) {
    // JSON strings are valid YAML scalars. Replace an existing scalar/block
    // without parsing or rewriting the artifact URLs and integrity fields.
    manifest = manifest.replace(/^releaseNotes:[^\n]*(?:\n[ \t]+[^\n]*)*\n?/m, '')
    manifest += `releaseNotes: ${JSON.stringify(releaseNotes)}\n`
  }
  fs.writeFileSync(manifestFile, manifest)
  return { version, artifactName, stagingPercentage }
}

const isCli = process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])
if (isCli) {
  const [manifestFile, version, rawPercentage] = process.argv.slice(2)
  const result = prepareUpdateManifest(
    path.resolve(manifestFile ?? ''),
    version ?? '',
    Number(rawPercentage),
    renderReleaseNotes(await readChangelogRelease(version))
  )
  process.stdout.write(`${JSON.stringify(result)}\n`)
}
