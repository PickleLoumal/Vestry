import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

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

export function prepareUpdateManifest(manifestFile, expectedVersion, stagingPercentage) {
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

  manifest = manifest.replace(/^stagingPercentage:\s*.*(?:\r?\n)?/m, '')
  manifest = `${manifest.trimEnd()}\nstagingPercentage: ${stagingPercentage}\n`
  fs.writeFileSync(manifestFile, manifest)
  return { version, artifactName, stagingPercentage }
}

const isCli = process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])
if (isCli) {
  const [manifestFile, version, rawPercentage] = process.argv.slice(2)
  const result = prepareUpdateManifest(
    path.resolve(manifestFile ?? ''),
    version ?? '',
    Number(rawPercentage)
  )
  process.stdout.write(`${JSON.stringify(result)}\n`)
}
