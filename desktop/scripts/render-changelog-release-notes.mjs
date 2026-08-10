#!/usr/bin/env node

import { createRequire } from 'node:module'
import { readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url))
const REPOSITORY_ROOT = path.resolve(SCRIPT_DIR, '..', '..')
const CHANGELOG_PATH = path.join(
  REPOSITORY_ROOT,
  'frontend/src/pages/ChangelogPage/data.ts'
)

function loadTypeScript() {
  const require = createRequire(import.meta.url)
  return require(
    path.join(REPOSITORY_ROOT, 'frontend/node_modules/typescript/lib/typescript.js')
  )
}

function callName(ts, expression) {
  return ts.isIdentifier(expression) ? expression.text : null
}

function readString(ts, node, label) {
  if (!ts.isStringLiteral(node) && !ts.isNoSubstitutionTemplateLiteral(node)) {
    throw new Error(`${label} must be a static string literal`)
  }
  return node.text
}

function parseItem(ts, node) {
  if (!ts.isCallExpression(node) || callName(ts, node.expression) !== 'item') {
    throw new Error('Changelog groups may contain only item(...) calls')
  }
  if (node.arguments.length !== 2) {
    throw new Error('item(...) must contain title and description')
  }
  return {
    title: readString(ts, node.arguments[0], 'Changelog item title'),
    description: readString(ts, node.arguments[1], 'Changelog item description'),
  }
}

function parseGroup(ts, node) {
  if (!ts.isCallExpression(node) || callName(ts, node.expression) !== 'group') {
    throw new Error('Changelog releases may contain only group(...) calls')
  }
  if (node.arguments.length !== 2 || !ts.isArrayLiteralExpression(node.arguments[1])) {
    throw new Error('group(...) must contain a type and static item array')
  }
  return {
    type: readString(ts, node.arguments[0], 'Changelog group type'),
    items: node.arguments[1].elements.map((itemNode) => parseItem(ts, itemNode)),
  }
}

function parseRelease(ts, node) {
  if (!ts.isCallExpression(node) || callName(ts, node.expression) !== 'release') {
    throw new Error('CHANGELOG_DATA may contain only release(...) calls')
  }
  if (node.arguments.length !== 6) {
    throw new Error('release(...) must contain six arguments')
  }
  const tagsNode = node.arguments[2]
  const groupsNode = node.arguments[5]
  if (!ts.isArrayLiteralExpression(tagsNode) || !ts.isArrayLiteralExpression(groupsNode)) {
    throw new Error('Release tags and groups must be static arrays')
  }
  return {
    version: readString(ts, node.arguments[0], 'Release version'),
    date: readString(ts, node.arguments[1], 'Release date'),
    tags: tagsNode.elements.map((tagNode) => readString(ts, tagNode, 'Release tag')),
    title: readString(ts, node.arguments[3], 'Release title'),
    description: readString(ts, node.arguments[4], 'Release description'),
    groups: groupsNode.elements.map((groupNode) => parseGroup(ts, groupNode)),
  }
}

export async function readChangelogRelease(version) {
  const ts = loadTypeScript()
  const source = await readFile(CHANGELOG_PATH, 'utf8')
  const sourceFile = ts.createSourceFile(
    CHANGELOG_PATH,
    source,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TS
  )
  let changelogArray = null
  for (const statement of sourceFile.statements) {
    if (!ts.isVariableStatement(statement)) continue
    for (const declaration of statement.declarationList.declarations) {
      if (
        ts.isIdentifier(declaration.name) &&
        declaration.name.text === 'CHANGELOG_DATA' &&
        declaration.initializer &&
        ts.isArrayLiteralExpression(declaration.initializer)
      ) {
        changelogArray = declaration.initializer
      }
    }
  }
  if (!changelogArray) {
    throw new Error(`Unable to find static CHANGELOG_DATA in ${CHANGELOG_PATH}`)
  }
  const matches = changelogArray.elements
    .map((node) => parseRelease(ts, node))
    .filter((entry) => entry.version === version)
  if (matches.length !== 1) {
    throw new Error(`Expected one changelog entry for ${version}, found ${matches.length}`)
  }
  return matches[0]
}

export function renderReleaseNotes(entry, sourceSha) {
  const lines = [
    entry.description,
    '',
    `Release date: ${entry.date}`,
    '',
    `Product areas: ${entry.tags.join(', ')}`,
  ]
  for (const group of entry.groups) {
    lines.push('', `## ${group.type}`)
    for (const item of group.items) {
      lines.push('', `### ${item.title}`, '', item.description)
    }
  }
  lines.push('', '---', '', `Build provenance: \`${sourceSha}\``, '')
  return lines.join('\n')
}

function parseArguments(argv) {
  const values = new Map()
  for (let index = 0; index < argv.length; index += 2) {
    const key = argv[index]
    const value = argv[index + 1]
    if (!key?.startsWith('--') || value === undefined) {
      throw new Error(
        'Usage: render-changelog-release-notes.mjs --version X.Y.Z ' +
          '--source-sha <sha> --output <path>'
      )
    }
    values.set(key, value)
  }
  const version = values.get('--version')
  const sourceSha = values.get('--source-sha')
  const output = values.get('--output')
  if (!version || !sourceSha || !output) {
    throw new Error('Version, source SHA, and output path are required')
  }
  if (!/^[0-9a-f]{40}$/.test(sourceSha)) {
    throw new Error('Source SHA must be a full lowercase commit SHA')
  }
  return { version, sourceSha, output }
}

async function main() {
  const { version, sourceSha, output } = parseArguments(process.argv.slice(2))
  const entry = await readChangelogRelease(version)
  const notes = renderReleaseNotes(entry, sourceSha)
  await writeFile(output, notes, 'utf8')
  console.log(`Rendered ${entry.groups.length} changelog groups for Vestry ${version}`)
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  main().catch((error) => {
    console.error(error.message)
    process.exitCode = 1
  })
}
