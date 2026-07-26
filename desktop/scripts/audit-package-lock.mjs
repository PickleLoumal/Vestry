#!/usr/bin/env node

import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
import { gunzipSync } from 'node:zlib'

const DEFAULT_REGISTRY_ENDPOINT =
  'https://registry.npmjs.org/-/npm/v1/security/advisories/bulk'
const SEVERITY_RANK = new Map([
  ['info', 0],
  ['low', 1],
  ['moderate', 2],
  ['high', 3],
  ['critical', 4],
])

function packageNameFromLockPath(packagePath, metadata) {
  if (typeof metadata.name === 'string' && metadata.name.trim()) {
    return metadata.name.trim()
  }
  const marker = 'node_modules/'
  const markerIndex = packagePath.lastIndexOf(marker)
  if (markerIndex === -1) return null
  const relative = packagePath.slice(markerIndex + marker.length)
  const segments = relative.split('/')
  if (segments[0]?.startsWith('@')) {
    return segments.length >= 2 ? `${segments[0]}/${segments[1]}` : null
  }
  return segments[0] || null
}

export function buildBulkAdvisoryPayload(lockfile, { omitDev = false } = {}) {
  if (!lockfile || typeof lockfile !== 'object' || Array.isArray(lockfile)) {
    throw new Error('package-lock root must be an object')
  }
  if (
    !lockfile.packages ||
    typeof lockfile.packages !== 'object' ||
    Array.isArray(lockfile.packages)
  ) {
    throw new Error('package-lock must contain a packages object')
  }

  const versionsByName = new Map()
  for (const [packagePath, metadata] of Object.entries(lockfile.packages)) {
    if (
      packagePath === '' ||
      !metadata ||
      typeof metadata !== 'object' ||
      metadata.link === true ||
      typeof metadata.version !== 'string' ||
      !metadata.version.trim() ||
      (omitDev && metadata.dev === true)
    ) {
      continue
    }
    const name = packageNameFromLockPath(packagePath, metadata)
    if (!name) {
      throw new Error(`cannot derive package name from lock entry: ${packagePath}`)
    }
    const versions = versionsByName.get(name) ?? new Set()
    versions.add(metadata.version)
    versionsByName.set(name, versions)
  }

  return Object.fromEntries(
    [...versionsByName.entries()]
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([name, versions]) => [name, [...versions].sort()])
  )
}

export function decodeBulkAdvisoryResponse(rawBody) {
  let body = Buffer.isBuffer(rawBody) ? rawBody : Buffer.from(rawBody)
  if (body.length >= 2 && body[0] === 0x1f && body[1] === 0x8b) {
    body = gunzipSync(body)
  }
  let parsed
  try {
    parsed = JSON.parse(body.toString('utf8'))
  } catch (error) {
    throw new Error(`npm bulk advisory response is not valid JSON: ${error.message}`)
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('npm bulk advisory response must be an object')
  }
  return parsed
}

export function advisoriesAtOrAbove(report, minimumSeverity) {
  const minimumRank = SEVERITY_RANK.get(minimumSeverity)
  if (minimumRank === undefined) {
    throw new Error(`unsupported audit severity: ${minimumSeverity}`)
  }

  const findings = []
  for (const [packageName, advisories] of Object.entries(report)) {
    if (!Array.isArray(advisories)) {
      throw new Error(`npm advisory list for ${packageName} must be an array`)
    }
    for (const advisory of advisories) {
      if (!advisory || typeof advisory !== 'object' || Array.isArray(advisory)) {
        throw new Error(`npm advisory for ${packageName} must be an object`)
      }
      const severity = String(advisory.severity ?? '').toLowerCase()
      const rank = SEVERITY_RANK.get(severity)
      if (rank === undefined) {
        throw new Error(`npm advisory for ${packageName} has unknown severity: ${severity}`)
      }
      if (rank >= minimumRank) {
        findings.push({
          packageName,
          severity,
          title: String(advisory.title ?? 'Untitled advisory'),
          url: String(advisory.url ?? ''),
        })
      }
    }
  }
  return findings.sort(
    (left, right) =>
      SEVERITY_RANK.get(right.severity) - SEVERITY_RANK.get(left.severity) ||
      left.packageName.localeCompare(right.packageName) ||
      left.title.localeCompare(right.title)
  )
}

export async function auditPackageLock({
  lockPath,
  minimumSeverity,
  omitDev = false,
  endpoint = DEFAULT_REGISTRY_ENDPOINT,
  fetchImplementation = fetch,
}) {
  const lockfile = JSON.parse(await readFile(lockPath, 'utf8'))
  const payload = buildBulkAdvisoryPayload(lockfile, { omitDev })
  if (Object.keys(payload).length === 0) {
    throw new Error(`no auditable packages found in ${lockPath}`)
  }

  const response = await fetchImplementation(endpoint, {
    method: 'POST',
    headers: {
      accept: 'application/json',
      'accept-encoding': 'identity',
      'content-type': 'application/json',
      'user-agent': 'vestry-lockfile-audit/1',
    },
    body: JSON.stringify(payload),
  })
  const rawBody = Buffer.from(await response.arrayBuffer())
  if (!response.ok) {
    const preview = rawBody.toString('utf8').slice(0, 500)
    throw new Error(`npm bulk advisory request failed (${response.status}): ${preview}`)
  }
  const report = decodeBulkAdvisoryResponse(rawBody)
  return {
    findings: advisoriesAtOrAbove(report, minimumSeverity),
    packageCount: Object.keys(payload).length,
  }
}

function parseArguments(argv) {
  const options = {
    lockPath: null,
    minimumSeverity: null,
    omitDev: false,
  }
  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index]
    if (argument === '--omit-dev') {
      options.omitDev = true
    } else if (argument === '--lock') {
      options.lockPath = argv[++index] ?? null
    } else if (argument === '--level') {
      options.minimumSeverity = argv[++index] ?? null
    } else {
      throw new Error(`unknown argument: ${argument}`)
    }
  }
  if (!options.lockPath) throw new Error('--lock is required')
  if (!options.minimumSeverity) throw new Error('--level is required')
  if (!SEVERITY_RANK.has(options.minimumSeverity)) {
    throw new Error(`unsupported audit severity: ${options.minimumSeverity}`)
  }
  return options
}

async function main() {
  const options = parseArguments(process.argv.slice(2))
  const result = await auditPackageLock(options)
  const scope = options.omitDev ? 'production' : 'all'
  if (result.findings.length === 0) {
    console.log(
      `npm lockfile audit passed: packages=${result.packageCount} scope=${scope} threshold=${options.minimumSeverity}`
    )
    return
  }
  for (const finding of result.findings) {
    console.error(
      `${finding.severity.toUpperCase()} ${finding.packageName}: ${finding.title}${
        finding.url ? ` (${finding.url})` : ''
      }`
    )
  }
  throw new Error(
    `${result.findings.length} npm advisories at or above ${options.minimumSeverity}`
  )
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(error.message)
    process.exitCode = 1
  })
}
