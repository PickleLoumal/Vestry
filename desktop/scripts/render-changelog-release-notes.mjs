#!/usr/bin/env node

import { readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url))
const REPOSITORY_ROOT = path.resolve(SCRIPT_DIR, '..', '..')
const CHANGELOG_PATH = path.join(
  REPOSITORY_ROOT,
  'frontend/src/pages/ChangelogPage/data.ts'
)

function createStaticParser(source, startIndex) {
  let index = startIndex

  function fail(message) {
    throw new Error(`${message} at changelog offset ${index}`)
  }

  function skipTrivia() {
    while (index < source.length) {
      if (/\s/.test(source[index])) {
        index += 1
        continue
      }
      if (source.startsWith('//', index)) {
        const newline = source.indexOf('\n', index + 2)
        index = newline === -1 ? source.length : newline + 1
        continue
      }
      if (source.startsWith('/*', index)) {
        const end = source.indexOf('*/', index + 2)
        if (end === -1) fail('Unterminated block comment')
        index = end + 2
        continue
      }
      break
    }
  }

  function parseHex(length, label) {
    const digits = source.slice(index, index + length)
    if (!new RegExp(`^[0-9a-fA-F]{${length}}$`).test(digits)) {
      fail(`Invalid ${label} escape`)
    }
    index += length
    return Number.parseInt(digits, 16)
  }

  function parseString() {
    const quote = source[index]
    index += 1
    let value = ''
    while (index < source.length) {
      const character = source[index]
      index += 1
      if (character === quote) return value
      if (quote === '`' && character === '$' && source[index] === '{') {
        fail('Template interpolation is not allowed')
      }
      if (character === '\n' || character === '\r') {
        if (quote !== '`') fail('Unescaped newline in string literal')
        value += character
        continue
      }
      if (character !== '\\') {
        value += character
        continue
      }

      if (index >= source.length) fail('Unterminated string escape')
      const escape = source[index]
      index += 1
      const simpleEscapes = {
        "'": "'",
        '"': '"',
        '`': '`',
        '\\': '\\',
        b: '\b',
        f: '\f',
        n: '\n',
        r: '\r',
        t: '\t',
        v: '\v',
        0: '\0',
      }
      if (Object.hasOwn(simpleEscapes, escape)) {
        value += simpleEscapes[escape]
      } else if (escape === 'x') {
        value += String.fromCodePoint(parseHex(2, 'hexadecimal'))
      } else if (escape === 'u' && source[index] === '{') {
        index += 1
        const end = source.indexOf('}', index)
        if (end === -1) fail('Unterminated Unicode code point escape')
        const digits = source.slice(index, end)
        if (!/^[0-9a-fA-F]{1,6}$/.test(digits)) fail('Invalid Unicode code point escape')
        const codePoint = Number.parseInt(digits, 16)
        if (codePoint > 0x10ffff) fail('Unicode code point is out of range')
        value += String.fromCodePoint(codePoint)
        index = end + 1
      } else if (escape === 'u') {
        value += String.fromCodePoint(parseHex(4, 'Unicode'))
      } else if (escape === '\n') {
        // JavaScript line continuation contributes no character.
      } else if (escape === '\r') {
        if (source[index] === '\n') index += 1
      } else {
        fail(`Unsupported string escape \\${escape}`)
      }
    }
    fail('Unterminated string literal')
  }

  function parseIdentifier() {
    const match = /^[A-Za-z_$][A-Za-z0-9_$]*/.exec(source.slice(index))
    if (!match) fail('Expected a function name')
    index += match[0].length
    return match[0]
  }

  function parseDelimited(close, parseEntry) {
    const entries = []
    skipTrivia()
    if (source[index] === close) {
      index += 1
      return entries
    }
    while (index < source.length) {
      entries.push(parseEntry())
      skipTrivia()
      if (source[index] === close) {
        index += 1
        return entries
      }
      if (source[index] !== ',') fail(`Expected ',' or '${close}'`)
      index += 1
      skipTrivia()
      if (source[index] === close) {
        index += 1
        return entries
      }
    }
    fail(`Unterminated '${close}' list`)
  }

  function parseValue() {
    skipTrivia()
    const character = source[index]
    if (character === "'" || character === '"' || character === '`') {
      return parseString()
    }
    if (character === '[') {
      index += 1
      return parseDelimited(']', parseValue)
    }
    const name = parseIdentifier()
    skipTrivia()
    if (source[index] !== '(') fail(`Only static function calls are allowed; found ${name}`)
    index += 1
    return { call: name, arguments: parseDelimited(')', parseValue) }
  }

  return { parseValue }
}

export function parseStaticChangelog(source) {
  const marker = 'export const CHANGELOG_DATA'
  const markerIndex = source.indexOf(marker)
  if (markerIndex === -1) {
    throw new Error(`Unable to find static CHANGELOG_DATA in ${CHANGELOG_PATH}`)
  }
  const assignmentIndex = source.indexOf('=', markerIndex + marker.length)
  if (assignmentIndex === -1) {
    throw new Error('CHANGELOG_DATA must have a static array initializer')
  }
  const changelog = createStaticParser(source, assignmentIndex + 1).parseValue()
  if (!Array.isArray(changelog)) {
    throw new Error('CHANGELOG_DATA must have a static array initializer')
  }
  return changelog
}

function readString(node, label) {
  if (typeof node !== 'string') {
    throw new Error(`${label} must be a static string literal`)
  }
  return node
}

function readCall(node, expectedName, argumentCount, label) {
  if (!node || node.call !== expectedName || !Array.isArray(node.arguments)) {
    throw new Error(`${label} must use ${expectedName}(...)`)
  }
  if (node.arguments.length !== argumentCount) {
    throw new Error(`${expectedName}(...) must contain ${argumentCount} arguments`)
  }
  return node.arguments
}

function parseItem(node) {
  if (!node || node.call !== 'item') {
    throw new Error('Changelog groups may contain only item(...) calls')
  }
  const arguments_ = readCall(node, 'item', 2, 'Changelog item')
  return {
    title: readString(arguments_[0], 'Changelog item title'),
    description: readString(arguments_[1], 'Changelog item description'),
  }
}

function parseGroup(node) {
  if (!node || node.call !== 'group') {
    throw new Error('Changelog releases may contain only group(...) calls')
  }
  const arguments_ = readCall(node, 'group', 2, 'Changelog group')
  if (!Array.isArray(arguments_[1])) {
    throw new Error('group(...) must contain a type and static item array')
  }
  return {
    type: readString(arguments_[0], 'Changelog group type'),
    items: arguments_[1].map(parseItem),
  }
}

function parseRelease(node) {
  if (!node || node.call !== 'release') {
    throw new Error('CHANGELOG_DATA may contain only release(...) calls')
  }
  const arguments_ = readCall(node, 'release', 6, 'Changelog release')
  const tagsNode = arguments_[2]
  const groupsNode = arguments_[5]
  if (!Array.isArray(tagsNode) || !Array.isArray(groupsNode)) {
    throw new Error('Release tags and groups must be static arrays')
  }
  return {
    version: readString(arguments_[0], 'Release version'),
    date: readString(arguments_[1], 'Release date'),
    tags: tagsNode.map((tagNode) => readString(tagNode, 'Release tag')),
    title: readString(arguments_[3], 'Release title'),
    description: readString(arguments_[4], 'Release description'),
    groups: groupsNode.map(parseGroup),
  }
}

export async function readChangelogRelease(version) {
  const source = await readFile(CHANGELOG_PATH, 'utf8')
  const matches = parseStaticChangelog(source)
    .map(parseRelease)
    .filter((entry) => entry.version === version)
  if (matches.length !== 1) {
    throw new Error(`Expected one changelog entry for ${version}, found ${matches.length}`)
  }
  if (!matches[0].groups.some(group => group.type === 'Highlights' && group.items.length > 0)) {
    throw new Error(`Changelog entry for ${version} requires nonempty Highlights`)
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
  if (sourceSha) lines.push('', '---', '', `Build provenance: \`${sourceSha}\``, '')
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
