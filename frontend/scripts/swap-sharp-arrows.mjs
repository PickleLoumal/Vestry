/**
 * One-shot codemod: move arrow icons from '@hugeicons/core-free-icons' to the
 * local sharp-cornered set at '@/components/common/sharpArrowIcons'.
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { execSync } from 'node:child_process'

const ARROWS = new Set([
  'ArrowRight01Icon',
  'ArrowLeft01Icon',
  'ArrowDown01Icon',
  'ArrowUp01Icon',
  'ArrowDownIcon',
  'ArrowUpIcon',
  'ArrowUpRight01Icon',
  'ArrowDownLeft01Icon',
  'ArrowLeftRightIcon',
  'ArrowReloadHorizontalIcon',
])

const files = execSync(
  "rg -l \"from '@hugeicons/core-free-icons'\" src --glob '*.tsx' --glob '*.ts'",
  { encoding: 'utf8' }
)
  .trim()
  .split('\n')
  .filter(Boolean)
  .filter((file) => !file.endsWith('sharpArrowIcons.ts'))

const importRe = /import\s*\{([^}]+)\}\s*from\s*'@hugeicons\/core-free-icons'/g

let changed = 0
for (const file of files) {
  const source = readFileSync(file, 'utf8')
  let movedNames = []
  const next = source.replace(importRe, (full, names) => {
    const parts = names
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean)
    const arrows = parts.filter((part) => ARROWS.has(part.split(/\s+as\s+/)[0]))
    if (arrows.length === 0) return full
    movedNames.push(...arrows)
    const rest = parts.filter((part) => !ARROWS.has(part.split(/\s+as\s+/)[0]))
    const sharpImport = `import {\n  ${arrows.join(',\n  ')},\n} from '@/components/common/sharpArrowIcons'`
    if (rest.length === 0) return sharpImport
    return `import {\n  ${rest.join(',\n  ')},\n} from '@hugeicons/core-free-icons'\n${sharpImport}`
  })
  if (movedNames.length > 0) {
    writeFileSync(file, next)
    changed += 1
    console.log(`${file}: ${movedNames.join(', ')}`)
  }
}
console.log(`\n${changed} files updated`)
