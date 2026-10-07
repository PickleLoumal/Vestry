import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export function auditProductResources(resources) {
  const excluded = [
    '.agents', 'artifacts', 'tests', 'tmp', 'packages', 'vestry-demo-assets',
    'frontend/brand-motion', 'frontend/dot-ui', 'frontend/previews',
    'frontend/src', 'frontend/node_modules', 'frontend/vite.svg',
    'backend/.agents', 'backend/artifacts', 'backend/tests', 'backend/tmp',
  ]
  const found = excluded.filter(relative => fs.existsSync(path.join(resources, relative)))
  if (found.length) throw new Error(`Non-product resources in desktop package: ${found.join(', ')}`)
  return { status: 'passed', excluded }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (!process.argv[2]) throw new Error('Usage: audit-product-resources.mjs resources-directory')
  if (!fs.statSync(process.argv[2]).isDirectory()) throw new Error('Resources directory is required')
  console.log(JSON.stringify(auditProductResources(path.resolve(process.argv[2]))))
}
