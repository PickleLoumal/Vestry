import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const workspaceLinks = new Map([
  ['frontend/package-lock.json', '../packages/runtime-contracts'],
  ['packages/cli/package-lock.json', '../runtime-contracts'],
])

export function validateLockfileSources(lock, relativeFile, repositoryRoot = root) {
  for (const [name, entry] of Object.entries(lock.packages ?? {})) {
    if (!entry.resolved) continue
    const expected = workspaceLinks.get(relativeFile)
    if (
      expected && name === 'node_modules/@vestry/runtime-contracts' &&
      entry.link === true && entry.resolved === expected
    ) {
      const target = fs.realpathSync(path.resolve(repositoryRoot, path.dirname(relativeFile), expected))
      if (target === path.join(fs.realpathSync(repositoryRoot), 'packages/runtime-contracts')) continue
    }
    if (entry.link !== true && entry.resolved.startsWith('https://registry.npmjs.org/')) continue
    throw new Error(`${relativeFile}: untrusted source for ${name}: ${entry.resolved}`)
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  for (const file of ['frontend/package-lock.json', 'desktop/package-lock.json', 'packages/runtime-contracts/package-lock.json', 'packages/telemetry/package-lock.json']) {
    validateLockfileSources(JSON.parse(fs.readFileSync(path.join(root, file), 'utf8')), file)
    console.log(`Validated package sources: ${file}`)
  }
}
