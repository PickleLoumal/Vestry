#!/usr/bin/env node

import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import {
  access,
  appendFile,
  mkdir,
  mkdtemp,
  readFile,
  rename,
  rm,
  rmdir,
  stat,
  writeFile,
} from 'node:fs/promises'
import { createReadStream } from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

const ACCEPTED_STATUS = 'Accepted'
const PENDING_STATUSES = new Set(['In Progress', 'Submitted'])
const DEFAULT_TIMEOUT_MINUTES = 45
const DEFAULT_POLL_SECONDS = 30
const MAX_CONSECUTIVE_QUERY_FAILURES = 3
const DEFAULT_COMMAND_TIMEOUT_MS = 5 * 60_000

class CommandError extends Error {
  constructor(command, result, output) {
    super(`${command} failed (${result})${output ? `: ${output}` : ''}`)
    this.name = 'CommandError'
    this.result = result
  }
}

export class NotarizationStatusError extends Error {
  constructor(submissionId, status) {
    super(`Apple notarization ${submissionId} finished with status ${status}`)
    this.name = 'NotarizationStatusError'
    this.submissionId = submissionId
    this.status = status
  }
}

export class NotarizationTimeoutError extends Error {
  constructor(submissionId, status, timeoutMs) {
    super(
      `Apple notarization ${submissionId} timed out after ${Math.round(timeoutMs / 60000)} minutes; ` +
        `the submission remains active at Apple with status ${status}`
    )
    this.name = 'NotarizationTimeoutError'
    this.submissionId = submissionId
    this.status = status
  }
}

export function requireBoundedInteger(
  name,
  rawValue,
  defaultValue,
  { minimum, maximum }
) {
  const value = rawValue === undefined || rawValue === '' ? defaultValue : Number(rawValue)
  if (!Number.isInteger(value) || value < minimum || value > maximum) {
    throw new Error(`${name} must be an integer between ${minimum} and ${maximum}`)
  }
  return value
}

export function parseNotaryJson(output, operation) {
  let parsed
  try {
    parsed = JSON.parse(output.trim())
  } catch (error) {
    throw new Error(`${operation} returned invalid JSON: ${error.message}`)
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error(`${operation} returned a non-object JSON value`)
  }
  return parsed
}

export function requireApiCredentials(environment) {
  const credentials = {
    key: environment.APPLE_API_KEY?.trim(),
    keyId: environment.APPLE_API_KEY_ID?.trim(),
    issuer: environment.APPLE_API_ISSUER?.trim(),
  }
  const missing = Object.entries(credentials)
    .filter(([, value]) => !value)
    .map(([name]) => name)
  if (missing.length > 0) {
    throw new Error(`Missing Apple notarization credentials: ${missing.join(', ')}`)
  }
  return credentials
}

export function authorizationArgs(credentials) {
  return [
    '--key',
    credentials.key,
    '--key-id',
    credentials.keyId,
    '--issuer',
    credentials.issuer,
  ]
}

export async function runCommand(
  command,
  args,
  { cwd, timeoutMs = DEFAULT_COMMAND_TIMEOUT_MS } = {}
) {
  return await new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd,
      env: process.env,
      stdio: ['ignore', 'pipe', 'pipe'],
      timeout: timeoutMs,
      killSignal: 'SIGKILL',
    })
    let stdout = ''
    let stderr = ''
    child.stdout.setEncoding('utf8')
    child.stderr.setEncoding('utf8')
    child.stdout.on('data', (chunk) => {
      stdout += chunk
    })
    child.stderr.on('data', (chunk) => {
      stderr += chunk
    })
    child.once('error', reject)
    child.once('close', (code, signal) => {
      if (code === 0) {
        resolve({ stdout, stderr })
        return
      }
      const output = [stderr.trim(), stdout.trim()].filter(Boolean).join('\n')
      const result = signal ? `signal ${signal}` : `code ${code}`
      reject(new CommandError(command, result, output))
    })
  })
}

export async function waitForNotarization({
  submissionId,
  queryStatus,
  timeoutMs,
  pollIntervalMs,
  sleep = (duration) => new Promise((resolve) => setTimeout(resolve, duration)),
  now = () => Date.now(),
  onUpdate = () => {},
}) {
  const startedAt = now()
  let pollCount = 0
  let consecutiveFailures = 0
  let lastStatus = 'Submitted'

  while (now() - startedAt < timeoutMs) {
    pollCount += 1
    try {
      const result = await queryStatus()
      const status = String(result.status ?? '').trim()
      if (!status) {
        throw new Error('Apple notarization info did not include a status')
      }
      lastStatus = status
      consecutiveFailures = 0
      await onUpdate({
        status,
        pollCount,
        elapsedMs: now() - startedAt,
        consecutiveFailures,
      })
      if (status === ACCEPTED_STATUS) {
        return { ...result, pollCount, elapsedMs: now() - startedAt }
      }
      if (!PENDING_STATUSES.has(status)) {
        throw new NotarizationStatusError(submissionId, status)
      }
    } catch (error) {
      if (error instanceof NotarizationStatusError) throw error
      consecutiveFailures += 1
      await onUpdate({
        status: lastStatus,
        pollCount,
        elapsedMs: now() - startedAt,
        consecutiveFailures,
        queryError: error.message,
      })
      if (consecutiveFailures >= MAX_CONSECUTIVE_QUERY_FAILURES) {
        throw new Error(
          `Apple notarization ${submissionId} status query failed ` +
            `${consecutiveFailures} consecutive times: ${error.message}`
        )
      }
    }

    const remainingMs = timeoutMs - (now() - startedAt)
    if (remainingMs > 0) {
      await sleep(Math.min(pollIntervalMs, remainingMs))
    }
  }

  throw new NotarizationTimeoutError(
    submissionId,
    lastStatus,
    timeoutMs
  )
}

async function sha256File(filePath) {
  const hash = createHash('sha256')
  await new Promise((resolve, reject) => {
    const input = createReadStream(filePath)
    input.on('data', (chunk) => hash.update(chunk))
    input.once('error', reject)
    input.once('end', resolve)
  })
  return hash.digest('hex')
}

async function writeJsonAtomic(filePath, value) {
  await mkdir(path.dirname(filePath), { recursive: true })
  const temporaryPath = `${filePath}.tmp`
  await writeFile(temporaryPath, `${JSON.stringify(value, null, 2)}\n`, {
    mode: 0o600,
  })
  await rename(temporaryPath, filePath)
}

async function readJsonIfPresent(filePath) {
  try {
    return parseNotaryJson(await readFile(filePath, 'utf8'), path.basename(filePath))
  } catch (error) {
    if (error?.code === 'ENOENT') return null
    throw error
  }
}

async function pathExists(filePath) {
  try {
    await access(filePath)
    return true
  } catch {
    return false
  }
}

function resolveNotarizationPaths(resolvedAppPath, environment) {
  const statePath = path.resolve(
    environment.VESTRY_NOTARIZATION_STATE ??
      path.join(path.dirname(path.dirname(resolvedAppPath)), 'notarization.json')
  )
  const archivePath = path.resolve(
    environment.VESTRY_NOTARIZATION_ARCHIVE ??
      path.join(path.dirname(statePath), `${path.basename(resolvedAppPath)}.zip`)
  )
  const logPath = path.resolve(
    environment.VESTRY_NOTARIZATION_LOG ??
      path.join(path.dirname(statePath), 'notarization-log.json')
  )
  return { archivePath, logPath, statePath }
}

function validatePersistedState(state, environment) {
  const expectedSourceSha = environment.VESTRY_NOTARIZATION_SOURCE_SHA?.trim()
  const expectedChannel = environment.VESTRY_NOTARIZATION_CHANNEL?.trim()
  if (expectedSourceSha && state.sourceSha !== expectedSourceSha) {
    throw new Error(
      `Persisted notarization source ${state.sourceSha ?? 'missing'} does not match ` +
        expectedSourceSha
    )
  }
  if (expectedChannel && state.releaseChannel !== expectedChannel) {
    throw new Error(
      `Persisted notarization channel ${state.releaseChannel ?? 'missing'} does not match ` +
        expectedChannel
    )
  }
}

async function createAppArchive({
  resolvedAppPath,
  archivePath,
  execute,
}) {
  await mkdir(path.dirname(archivePath), { recursive: true })
  const temporaryArchive = `${archivePath}.${process.pid}.tmp`
  await rm(temporaryArchive, { force: true })
  try {
    await execute(
      'ditto',
      [
        '-c',
        '-k',
        '--norsrc',
        '--keepParent',
        path.basename(resolvedAppPath),
        temporaryArchive,
      ],
      { cwd: path.dirname(resolvedAppPath), timeoutMs: 10 * 60_000 }
    )
    await rename(temporaryArchive, archivePath)
  } finally {
    await rm(temporaryArchive, { force: true })
  }
  return await sha256File(archivePath)
}

async function appendRestoreOutput(environment, restored, submissionId = '') {
  if (environment.GITHUB_OUTPUT) {
    await appendFile(
      environment.GITHUB_OUTPUT,
      `restored=${restored ? 'true' : 'false'}\n`
    )
    if (submissionId) {
      await appendFile(environment.GITHUB_OUTPUT, `submission_id=${submissionId}\n`)
    }
  }
  if (restored && environment.GITHUB_ENV) {
    await appendFile(
      environment.GITHUB_ENV,
      'VESTRY_NOTARIZATION_APP_ALREADY_RESTORED=1\n'
    )
  }
}

export async function restorePersistedNotarizationApp({
  appPath,
  environment = process.env,
  execute = runCommand,
  reportOutput = true,
}) {
  const resolvedAppPath = path.resolve(appPath)
  const { archivePath, statePath } = resolveNotarizationPaths(
    resolvedAppPath,
    environment
  )
  const state = await readJsonIfPresent(statePath)
  if (!state) {
    if (reportOutput) await appendRestoreOutput(environment, false)
    return null
  }
  validatePersistedState(state, environment)

  if (!(await pathExists(archivePath))) {
    if (state.submissionId) {
      throw new Error(
        `Persisted Apple submission ${state.submissionId} has no signed App archive`
      )
    }
    if (reportOutput) await appendRestoreOutput(environment, false)
    return null
  }

  const expectedArchiveHash = state.archiveSha256
  if (!expectedArchiveHash) {
    throw new Error('Persisted notarization archive has no recorded SHA-256')
  }
  const actualArchiveHash = await sha256File(archivePath)
  if (actualArchiveHash !== expectedArchiveHash) {
    throw new Error(
      `Persisted notarization archive SHA-256 mismatch: expected ` +
        `${expectedArchiveHash}, received ${actualArchiveHash}`
    )
  }

  const destinationDirectory = path.dirname(resolvedAppPath)
  await mkdir(destinationDirectory, { recursive: true })
  const temporaryDirectory = await mkdtemp(
    path.join(destinationDirectory, '.vestry-notary-restore-')
  )
  try {
    await execute(
      'ditto',
      ['-x', '-k', archivePath, temporaryDirectory],
      { timeoutMs: 10 * 60_000 }
    )
    const extractedApp = path.join(
      temporaryDirectory,
      state.app ?? path.basename(resolvedAppPath)
    )
    const extractedInfo = await stat(extractedApp)
    if (!extractedInfo.isDirectory() || path.extname(extractedApp) !== '.app') {
      throw new Error(`Persisted notarization archive does not contain ${state.app}`)
    }
    await execute('codesign', ['--verify', '--deep', '--strict', extractedApp])
    await rm(resolvedAppPath, { recursive: true, force: true })
    await rename(extractedApp, resolvedAppPath)
  } finally {
    await rm(temporaryDirectory, { recursive: true, force: true })
  }

  const submissionId = String(state.submissionId ?? '').trim()
  if (reportOutput) {
    await appendRestoreOutput(environment, true, submissionId)
  }
  console.log(
    `Restored persisted signed application: ` +
      `submission=${submissionId || 'not-submitted'} archive=${archivePath}`
  )
  return state
}

async function appendGitHubMetadata(environment, submissionId, message) {
  if (environment.GITHUB_OUTPUT) {
    await appendFile(environment.GITHUB_OUTPUT, `submission_id=${submissionId}\n`)
  }
  if (environment.GITHUB_STEP_SUMMARY) {
    await appendFile(
      environment.GITHUB_STEP_SUMMARY,
      `### Apple notarization\n\n- Submission ID: \`${submissionId}\`\n- ${message}\n`
    )
  }
}

async function fetchNotarizationLog({
  submissionId,
  credentials,
  logPath,
  execute,
}) {
  try {
    await execute(
      'xcrun',
      [
        'notarytool',
        'log',
        submissionId,
        logPath,
        ...authorizationArgs(credentials),
      ],
      { timeoutMs: 2 * 60_000 }
    )
    return logPath
  } catch (error) {
    console.warn(
      `Unable to fetch Apple notarization log for ${submissionId}: ${error.message}`
    )
    return null
  }
}

export async function notarizeMacApp({
  appPath,
  environment = process.env,
  execute = runCommand,
  sleep,
  now,
}) {
  const resolvedAppPath = path.resolve(appPath)
  const { archivePath, logPath, statePath } = resolveNotarizationPaths(
    resolvedAppPath,
    environment
  )
  let persistedState = await readJsonIfPresent(statePath)
  if (persistedState) {
    validatePersistedState(persistedState, environment)
    if (environment.VESTRY_NOTARIZATION_APP_ALREADY_RESTORED !== '1') {
      await restorePersistedNotarizationApp({
        appPath: resolvedAppPath,
        environment,
        execute,
        reportOutput: false,
      })
      persistedState = await readJsonIfPresent(statePath)
    } else {
      await execute('codesign', ['--verify', '--deep', '--strict', resolvedAppPath])
    }
  }
  const appInfo = await stat(resolvedAppPath)
  if (!appInfo.isDirectory() || path.extname(resolvedAppPath) !== '.app') {
    throw new Error(`Expected a macOS .app bundle: ${resolvedAppPath}`)
  }

  const credentials = requireApiCredentials(environment)
  await access(credentials.key)
  const timeoutMinutes = requireBoundedInteger(
    'VESTRY_NOTARIZATION_TIMEOUT_MINUTES',
    environment.VESTRY_NOTARIZATION_TIMEOUT_MINUTES,
    DEFAULT_TIMEOUT_MINUTES,
    { minimum: 5, maximum: 1440 }
  )
  const pollSeconds = requireBoundedInteger(
    'VESTRY_NOTARIZATION_POLL_SECONDS',
    environment.VESTRY_NOTARIZATION_POLL_SECONDS,
    DEFAULT_POLL_SECONDS,
    { minimum: 5, maximum: 300 }
  )
  const attemptStartedAt = new Date().toISOString()
  let submissionId = String(persistedState?.submissionId ?? '').trim() || null
  let state = persistedState ?? {
    schemaVersion: 2,
    app: path.basename(resolvedAppPath),
    sourceSha: environment.VESTRY_NOTARIZATION_SOURCE_SHA?.trim() ?? null,
    releaseChannel: environment.VESTRY_NOTARIZATION_CHANNEL?.trim() ?? null,
    status: 'Preparing',
    startedAt: attemptStartedAt,
    updatedAt: attemptStartedAt,
  }
  validatePersistedState(state, environment)
  state = {
    ...state,
    attemptStartedAt,
    updatedAt: attemptStartedAt,
  }
  await writeJsonAtomic(statePath, state)

  try {
    if (state.status === ACCEPTED_STATUS && state.stapled === true) {
      await execute('xcrun', ['stapler', 'staple', '-v', resolvedAppPath])
      await execute('xcrun', ['stapler', 'validate', '-v', resolvedAppPath])
      console.log(
        `Reused accepted and stapled application: id=${submissionId ?? 'unknown'}`
      )
      return state
    }

    if (!state.archiveSha256) {
      console.log(`Preparing notarization archive for ${path.basename(resolvedAppPath)}`)
      state = {
        ...state,
        archiveSha256: await createAppArchive({
          resolvedAppPath,
          archivePath,
          execute,
        }),
        status: 'Prepared',
        updatedAt: new Date().toISOString(),
      }
      await writeJsonAtomic(statePath, state)
    }

    if (!submissionId) {
      console.log('Submitting signed application to Apple Notary Service')
      const submitResult = await execute(
        'xcrun',
        [
          'notarytool',
          'submit',
          archivePath,
          ...authorizationArgs(credentials),
          '--no-wait',
          '--output-format',
          'json',
        ],
        // --no-wait skips processing, not upload; the workflow owns the outer timeout.
        { timeoutMs: 0 }
      )
      const submission = parseNotaryJson(submitResult.stdout, 'notarytool submit')
      submissionId = String(submission.id ?? '').trim()
      if (!submissionId) {
        throw new Error('notarytool submit did not return a submission ID')
      }
      state = {
        ...state,
        submissionId,
        status: String(submission.status ?? 'Submitted'),
        submittedAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      }
      await writeJsonAtomic(statePath, state)
    } else {
      console.log(`Resuming Apple notarization submission: id=${submissionId}`)
    }
    await appendGitHubMetadata(
      environment,
      submissionId,
      `Polling every ${pollSeconds}s with a ${timeoutMinutes}m project timeout.`
    )
    console.log(`Apple notarization active: id=${submissionId}`)

    const result = await waitForNotarization({
      submissionId,
      timeoutMs: timeoutMinutes * 60_000,
      pollIntervalMs: pollSeconds * 1_000,
      sleep,
      now,
      queryStatus: async () => {
        const infoResult = await execute(
          'xcrun',
          [
            'notarytool',
            'info',
            submissionId,
            ...authorizationArgs(credentials),
            '--output-format',
            'json',
          ],
          { timeoutMs: 2 * 60_000 }
        )
        return parseNotaryJson(infoResult.stdout, 'notarytool info')
      },
      onUpdate: async ({
        status,
        pollCount,
        elapsedMs,
        consecutiveFailures,
        queryError,
      }) => {
        const elapsedSeconds = Math.round(elapsedMs / 1000)
        state = {
          ...state,
          status,
          monitoringStatus: 'Polling',
          pollCount,
          elapsedSeconds,
          consecutiveQueryFailures: consecutiveFailures,
          error: null,
          logPath: null,
          updatedAt: new Date().toISOString(),
        }
        if (queryError) state.lastQueryError = queryError
        else delete state.lastQueryError
        await writeJsonAtomic(statePath, state)
        const detail = queryError
          ? ` query_error=${JSON.stringify(queryError)}`
          : ''
        console.log(
          `Apple notarization heartbeat: id=${submissionId} status=${JSON.stringify(status)} ` +
            `elapsed=${elapsedSeconds}s poll=${pollCount}${detail}`
        )
      },
    })

    console.log(`Stapling Apple notarization ticket: id=${submissionId}`)
    await execute('xcrun', ['stapler', 'staple', '-v', resolvedAppPath])
    await execute('xcrun', ['stapler', 'validate', '-v', resolvedAppPath])
    state = {
      ...state,
      status: ACCEPTED_STATUS,
      monitoringStatus: 'Completed',
      pollCount: result.pollCount,
      elapsedSeconds: Math.round(result.elapsedMs / 1000),
      stapled: true,
      error: null,
      logPath: null,
      updatedAt: new Date().toISOString(),
    }
    await writeJsonAtomic(statePath, state)
    if (environment.GITHUB_STEP_SUMMARY) {
      await appendFile(
        environment.GITHUB_STEP_SUMMARY,
        `- Result: accepted and stapled after ${state.elapsedSeconds}s.\n`
      )
    }
    console.log(
      `Apple notarization complete: id=${submissionId} elapsed=${state.elapsedSeconds}s`
    )
    return state
  } catch (error) {
    let fetchedLogPath = null
    if (submissionId && !(error instanceof NotarizationTimeoutError)) {
      fetchedLogPath = await fetchNotarizationLog({
        submissionId,
        credentials,
        logPath,
        execute,
      })
    }
    state = {
      ...state,
      status:
        error instanceof NotarizationStatusError ||
        error instanceof NotarizationTimeoutError
          ? error.status
          : 'Failed',
      monitoringStatus:
        error instanceof NotarizationTimeoutError ? 'Timed Out' : 'Failed',
      error: error.message,
      logPath: fetchedLogPath ? path.basename(fetchedLogPath) : null,
      updatedAt: new Date().toISOString(),
    }
    await writeJsonAtomic(statePath, state)
    throw error
  }
}

export async function cleanupNotarizationState({
  appPath,
  environment = process.env,
}) {
  const resolvedAppPath = path.resolve(appPath)
  const { archivePath, logPath, statePath } = resolveNotarizationPaths(
    resolvedAppPath,
    environment
  )
  const state = await readJsonIfPresent(statePath)
  if (!state) return false
  validatePersistedState(state, environment)
  if (state.status !== ACCEPTED_STATUS || state.stapled !== true) {
    throw new Error('Refusing to clean incomplete notarization recovery state')
  }
  const stateDirectory = path.dirname(statePath)
  for (const filePath of [archivePath, logPath, statePath]) {
    if (path.dirname(filePath) !== stateDirectory) {
      throw new Error('Notarization recovery files must share one state directory')
    }
  }
  await rm(statePath + '.packages', { recursive: true, force: true })
  await rm(statePath + '.packages.tmp', { recursive: true, force: true })
  await Promise.all(
    [archivePath, logPath, statePath].map((filePath) => rm(filePath, { force: true }))
  )
  try {
    await rmdir(stateDirectory)
  } catch (error) {
    if (error?.code !== 'ENOTEMPTY') throw error
  }
  console.log(`Cleaned notarization recovery state: ${stateDirectory}`)
  return true
}

async function main() {
  const [modeOrPath, optionalPath] = process.argv.slice(2)
  if (modeOrPath === '--restore-if-available') {
    if (!optionalPath) {
      throw new Error('Usage: notarize-macos.mjs --restore-if-available <path-to-app>')
    }
    const restored = await restorePersistedNotarizationApp({
      appPath: optionalPath,
    })
    if (!restored) console.log('No persisted notarization state is available')
    return
  }
  if (modeOrPath === '--cleanup-state') {
    if (!optionalPath) {
      throw new Error('Usage: notarize-macos.mjs --cleanup-state <path-to-app>')
    }
    await cleanupNotarizationState({ appPath: optionalPath })
    return
  }
  const appPath = modeOrPath
  if (!appPath) {
    throw new Error(
      'Usage: notarize-macos.mjs <path-to-app> | ' +
        '--restore-if-available <path-to-app> | --cleanup-state <path-to-app>'
    )
  }
  await notarizeMacApp({ appPath })
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(error.message)
    process.exitCode = 1
  })
}
