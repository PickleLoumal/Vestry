#!/usr/bin/env node

import { execFile as execFileCallback } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { chmod, copyFile, mkdir, readFile, rm, stat, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import path from 'node:path'
import { promisify } from 'node:util'
import { fileURLToPath, pathToFileURL } from 'node:url'

const execFile = promisify(execFileCallback)
const SECURITY = '/usr/bin/security'

function requireValue(name, value) {
  const normalized = value?.trim()
  if (!normalized) throw new Error(`${name} is required`)
  return normalized
}

function resolveCertificatePath(link, cwd) {
  if (link.startsWith('~/')) return path.join(homedir(), link.slice(2))
  if (link.startsWith('file://')) return fileURLToPath(link)
  return path.resolve(cwd, link)
}

function decodeCertificate(link) {
  const mimeMatch = /^data:.*;base64,/.exec(link)
  if (!mimeMatch && link.length <= 2048 && !link.endsWith('=')) return null

  const encoded = link.slice(mimeMatch?.[0].length ?? 0).replace(/\s/g, '')
  if (!encoded || !/^[A-Za-z0-9+/]*={0,2}$/.test(encoded)) {
    throw new Error('CSC_LINK contains invalid base64 certificate data')
  }
  const certificate = Buffer.from(encoded, 'base64')
  if (certificate.length === 0) {
    throw new Error('CSC_LINK decoded to an empty certificate')
  }
  return certificate
}

export function parseKeychainList(output) {
  return output
    .split('\n')
    .map((line) => line.trim().replace(/^"|"$/g, ''))
    .filter(Boolean)
}

export async function materializeCertificate(link, outputPath, options = {}) {
  const cwd = options.cwd ?? process.cwd()
  const fetchImpl = options.fetchImpl ?? globalThis.fetch
  const normalized = requireValue('CSC_LINK', link)

  await mkdir(path.dirname(outputPath), { recursive: true })
  if (normalized.startsWith('https://')) {
    const response = await fetchImpl(normalized, { redirect: 'error' })
    if (!response.ok) {
      throw new Error(`Unable to download signing certificate: HTTP ${response.status}`)
    }
    await writeFile(outputPath, Buffer.from(await response.arrayBuffer()), {
      mode: 0o600,
    })
  } else {
    const decoded = decodeCertificate(normalized)
    if (decoded) {
      await writeFile(outputPath, decoded, { mode: 0o600 })
    } else {
      const sourcePath = resolveCertificatePath(normalized, cwd)
      const source = await stat(sourcePath).catch(() => null)
      if (!source?.isFile()) {
        throw new Error(`Signing certificate is not a file: ${sourcePath}`)
      }
      await copyFile(sourcePath, outputPath)
      await chmod(outputPath, 0o600)
    }
  }
  return outputPath
}

async function runSecurity(args) {
  const result = await execFile(SECURITY, args, { encoding: 'utf8' })
  return result.stdout
}

function keychainFiles(keychainPath) {
  return {
    certificatePath: `${keychainPath}.p12`,
    statePath: `${keychainPath}.search-list.json`,
  }
}

export async function cleanupSigningKeychain(keychainPath, options = {}) {
  const run = options.runSecurity ?? runSecurity
  const { certificatePath, statePath } = keychainFiles(keychainPath)
  const state = await readFile(statePath, 'utf8')
    .then((value) => JSON.parse(value))
    .catch(() => null)

  let restoreError = null
  if (Array.isArray(state?.keychains)) {
    await run(['list-keychains', '-d', 'user', '-s', ...state.keychains]).catch(
      (error) => {
        restoreError = error
      }
    )
  }
  await run(['delete-keychain', keychainPath]).catch(() => undefined)
  await rm(certificatePath, { force: true })
  if (restoreError) {
    throw new Error(`Unable to restore the macOS keychain search list: ${restoreError.message}`)
  }
  await rm(statePath, { force: true })
}

export async function prepareSigningKeychain(options) {
  const certificateLink = requireValue('CSC_LINK', options.certificateLink)
  const certificatePassword = requireValue(
    'CSC_KEY_PASSWORD',
    options.certificatePassword
  )
  const keychainPath = path.resolve(
    requireValue('keychain path', options.keychainPath)
  )
  if (!keychainPath.endsWith('.keychain-db')) {
    throw new Error('Signing keychain path must end in .keychain-db')
  }

  const run = options.runSecurity ?? runSecurity
  const passwordFactory = options.passwordFactory ?? (() => randomBytes(32).toString('base64'))
  const materialize = options.materializeCertificate ?? materializeCertificate
  const { certificatePath, statePath } = keychainFiles(keychainPath)
  const keychainPassword = passwordFactory()

  await cleanupSigningKeychain(keychainPath, { runSecurity: run })
  const originalKeychains = parseKeychainList(
    await run(['list-keychains', '-d', 'user'])
  )
  await writeFile(statePath, JSON.stringify({ keychains: originalKeychains }), {
    mode: 0o600,
  })

  try {
    await materialize(certificateLink, certificatePath, {
      cwd: options.cwd,
      fetchImpl: options.fetchImpl,
    })
    await run(['create-keychain', '-p', keychainPassword, keychainPath])
    await run(['unlock-keychain', '-p', keychainPassword, keychainPath])
    await run(['set-keychain-settings', keychainPath])
    await run([
      'import',
      certificatePath,
      '-k',
      keychainPath,
      '-T',
      '/usr/bin/codesign',
      '-T',
      '/usr/bin/productbuild',
      '-P',
      certificatePassword,
    ])
    await run([
      'set-key-partition-list',
      '-S',
      'apple-tool:,apple:',
      '-s',
      '-k',
      keychainPassword,
      keychainPath,
    ])
    await run([
      'list-keychains',
      '-d',
      'user',
      '-s',
      keychainPath,
      ...originalKeychains,
    ])
    return { keychainPath }
  } catch (error) {
    await cleanupSigningKeychain(keychainPath, { runSecurity: run }).catch(
      () => undefined
    )
    throw error
  }
}

async function main(argv = process.argv.slice(2)) {
  const [command, keychainPath] = argv
  if (!keychainPath || !['prepare', 'cleanup'].includes(command)) {
    throw new Error(
      'Usage: prepare-macos-signing-keychain.mjs <prepare|cleanup> <keychain-path>'
    )
  }
  if (command === 'cleanup') {
    await cleanupSigningKeychain(keychainPath)
    return
  }
  await prepareSigningKeychain({
    certificateLink: process.env.CSC_LINK,
    certificatePassword: process.env.CSC_KEY_PASSWORD,
    keychainPath,
  })
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(error.message)
    process.exitCode = 1
  })
}
