import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import { fileURLToPath } from 'node:url'

export function runtimeCacheKey(repo) {
  const inputs = [
    'desktop/requirements-runtime.lock', 'desktop/requirements-runtime-build.lock',
    'desktop/scripts/prepare-resources.sh', 'desktop/scripts/prepare-genui-resources.sh',
    'desktop/scripts/install-pg-contrib.sh', 'desktop/scripts/prune-runtime-bytecode.sh',
    'desktop/scripts/prepare-pdf-runtime.py', 'desktop/pdf-runtime-osx-arm64.lock',
    'desktop/scripts/prepare-spreadsheet-runtime.py',
  ]
  const hash = crypto.createHash('sha256').update('runtime-layout-2\n')
  for (const name of inputs) hash.update(name).update('\0').update(fs.readFileSync(path.join(repo, name))).update('\0')
  return hash.digest('hex')
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.stdout.write(`${runtimeCacheKey(path.resolve(process.argv[2] ?? '.'))}\n`)
}
