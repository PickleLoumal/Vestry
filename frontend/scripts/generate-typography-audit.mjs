import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import ts from 'typescript'

const frontendRoot = path.resolve(import.meta.dirname, '..')
const workspaceRoot = path.resolve(frontendRoot, '..')
const outputPath = path.join(frontendRoot, 'src/stories/generated/typography-audit.json')

const roots = [path.join(frontendRoot, 'src'), path.join(workspaceRoot, 'desktop/src')]
const supportedExtensions = new Set(['.ts', '.tsx', '.css'])

const excludedPathPatterns = [
  /\.test\.[jt]sx?$/,
  /\.stories\.[jt]sx?$/,
  /\/__tests__\//,
  /\/generated\//,
  /\/pages\/ChangelogPage\/data\.ts$/,
]

const typographyTokenPattern =
  /(^|:)(text-|font-|leading-|tracking-|uppercase$|lowercase$|capitalize$|normal-case$|italic$|not-italic$|underline$|no-underline$|tabular-nums$|proportional-nums$|lining-nums$|oldstyle-nums$|slashed-zero$|ordinal$|antialiased$|subpixel-antialiased$|\[font-|\[text-wrap)/

const definingTypographyTokenPattern =
  /(^|:)(text-(xs$|sm$|base$|lg$|xl$|[2-9]xl$|\[(?:clamp\(|[0-9.]+(?:px|rem|em))[^\]]*\]$)|font-(sans$|serif$|mono$|thin$|extralight$|light$|normal$|medium$|semibold$|bold$|extrabold$|black$|\[)|leading-|tracking-|uppercase$|lowercase$|capitalize$|normal-case$|italic$|not-italic$|tabular-nums$|proportional-nums$|lining-nums$|oldstyle-nums$|slashed-zero$|ordinal$|antialiased$|subpixel-antialiased$|\[font-|\[text-wrap)/

const typographyCssPropertyPattern =
  /^(font(?:-family|-size|-weight|-style|-variant|-feature-settings|-variation-settings|-optical-sizing)?|line-height|letter-spacing|text-transform|text-decoration)$/

const specialistPathPattern = /\/(landing|ResearchPage|ArticlesPage)\//

function relativeLabel(filePath) {
  const relative = path.relative(workspaceRoot, filePath).split(path.sep).join('/')
  return relative.startsWith('frontend/') ? relative.slice('frontend/'.length) : relative
}

function scopeForPath(filePath) {
  const label = `/${relativeLabel(filePath)}`
  if (label.startsWith('/desktop/')) return 'Electron shell'
  if (label.endsWith('/index.css') || label.endsWith('/GlobalNav.css')) return 'Global CSS'
  if (label.includes('/components/widgets/') || label.includes('/StreamingAnswerPreview.tsx')) {
    return 'Chat answer'
  }
  if (label.includes('/pages/ChatPage/')) return 'Chat chrome and activity'
  if (specialistPathPattern.test(label)) return 'Specialist'
  return 'Core application'
}

async function collectFiles(directory) {
  const entries = await readdir(directory, { withFileTypes: true })
  const files = []
  for (const entry of entries) {
    const filePath = path.join(directory, entry.name)
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules' || entry.name === 'storybook-static') continue
      files.push(...(await collectFiles(filePath)))
      continue
    }
    if (!supportedExtensions.has(path.extname(entry.name))) continue
    if (excludedPathPatterns.some((pattern) => pattern.test(filePath))) continue
    files.push(filePath)
  }
  return files
}

function typographySignature(value) {
  const sourceTokens = value.trim().split(/\s+/)
  if (!sourceTokens.some((token) => definingTypographyTokenPattern.test(token))) return null
  const tokens = sourceTokens.filter((token) => typographyTokenPattern.test(token))
  return tokens.length > 0 ? tokens.join(' ') : null
}

function addUsage(usages, { signature, kind, scope, source, line }) {
  const key = `${kind}\u0000${scope}\u0000${signature}`
  const usage = usages.get(key) ?? { signature, kind, scope, count: 0, sources: new Map() }
  usage.count += 1
  const lines = usage.sources.get(source) ?? new Set()
  lines.add(line)
  usage.sources.set(source, lines)
  usages.set(key, usage)
}

function collectClassLiterals(filePath, source, usages) {
  if (!/\.tsx?$/.test(filePath)) return
  const sourceFile = ts.createSourceFile(
    filePath,
    source,
    ts.ScriptTarget.Latest,
    true,
    filePath.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS
  )
  const scope = scopeForPath(filePath)
  const sourceLabel = relativeLabel(filePath)

  function visit(node) {
    if (ts.isStringLiteralLike(node)) {
      const signature = typographySignature(node.text)
      if (signature) {
        const line = sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile)).line + 1
        addUsage(usages, {
          signature,
          kind: 'utility',
          scope,
          source: sourceLabel,
          line,
        })
      }
    }
    ts.forEachChild(node, visit)
  }

  visit(sourceFile)
}

function collectCssDeclarations(filePath, source, usages) {
  const scope = scopeForPath(filePath)
  const sourceLabel = relativeLabel(filePath)
  source.split('\n').forEach((lineText, index) => {
    for (const match of lineText.matchAll(/([a-z-]+)\s*:\s*([^;}{]+)\s*;?/g)) {
      const property = match[1]
      if (!typographyCssPropertyPattern.test(property)) continue
      addUsage(usages, {
        signature: `${property}: ${match[2].trim()}`,
        kind: 'css',
        scope,
        source: sourceLabel,
        line: index + 1,
      })
    }
  })
}

const files = (await Promise.all(roots.map(collectFiles))).flat().sort()
const usages = new Map()

for (const filePath of files) {
  const source = await readFile(filePath, 'utf8')
  collectClassLiterals(filePath, source, usages)
  collectCssDeclarations(filePath, source, usages)
}

const result = Array.from(usages.values())
  .map((usage) => ({
    signature: usage.signature,
    kind: usage.kind,
    scope: usage.scope,
    count: usage.count,
    sources: Array.from(usage.sources.entries())
      .map(([source, lines]) => ({ source, lines: Array.from(lines).sort((a, b) => a - b) }))
      .sort((a, b) => a.source.localeCompare(b.source)),
  }))
  .sort(
    (a, b) =>
      a.scope.localeCompare(b.scope) || b.count - a.count || a.signature.localeCompare(b.signature)
  )

await mkdir(path.dirname(outputPath), { recursive: true })
await writeFile(outputPath, `${JSON.stringify(result, null, 2)}\n`)
console.info(`Generated ${result.length} typography recipes from ${files.length} source files.`)
