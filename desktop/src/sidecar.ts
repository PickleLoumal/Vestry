import { type ChildProcess, spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import * as fs from 'node:fs'
import * as net from 'node:net'
import * as path from 'node:path'
import * as readline from 'node:readline'
import { StringDecoder } from 'node:string_decoder'
import type { RuntimePaths } from './paths'

/**
 * Lifecycle of the single Python sidecar (embedded PG + FastAPI + SPA).
 *
 * The sidecar prints a line protocol on stdout:
 *   VESTRY_DESKTOP_PG_READY port=5842 reused=false
 *   VESTRY_DESKTOP_READY port=8642
 *   VESTRY_DESKTOP_FATAL stage=... error=...
 *
 * In unpackaged dev, Electron may restart (tsup --watch) while Vite stays
 * up. We therefore prefer attaching to a healthy API on the preferred port
 * instead of cold-booting, and we leave an attached sidecar alive across
 * those Electron restarts so Vite's proxy does not see ECONNREFUSED.
 */

export const DEFAULT_API_PORT = 8642
export const DESKTOP_SIDECAR_PROTOCOL = 3

/** Observe this launch's protocol without owning the detached writer's lifetime. */
function followSidecarLog(logFile: string, offset: number, onLine: (line: string) => void): () => void {
  const fd = fs.openSync(logFile, 'r')
  const buffer = Buffer.alloc(64 * 1024)
  const decoder = new StringDecoder('utf8')
  let pending = ''
  let stopped = false

  const drain = () => {
    const size = fs.fstatSync(fd).size
    while (offset < size) {
      const count = fs.readSync(fd, buffer, 0, Math.min(buffer.length, size - offset), offset)
      if (!count) break
      offset += count
      pending += decoder.write(buffer.subarray(0, count))
      let end: number
      while ((end = pending.indexOf('\n')) !== -1) {
        const line = pending.slice(0, end).replace(/\r$/, '')
        pending = pending.slice(end + 1)
        onLine(line)
      }
    }
  }
  const timer = setInterval(drain, 100)
  timer.unref()
  return () => {
    if (stopped) return
    stopped = true
    clearInterval(timer)
    try {
      drain()
      pending += decoder.end()
      if (pending) onLine(pending)
    } finally {
      fs.closeSync(fd)
    }
  }
}

export function desktopRuntimeEnvironment(
  dataHome: string,
  baseEnvironment: NodeJS.ProcessEnv = process.env
): NodeJS.ProcessEnv {
  const cacheRoot = path.join(dataHome, 'cache')
  const directories = {
    VESTRY_AUTOMATION_ROOT: path.join(dataHome, 'automations'),
    VESTRY_SCOUT_MEMORY_ROOT: path.join(dataHome, 'scout-memory'),
    MPLCONFIGDIR: path.join(cacheRoot, 'matplotlib'),
    XDG_CACHE_HOME: path.join(cacheRoot, 'xdg'),
    NUMBA_CACHE_DIR: path.join(cacheRoot, 'numba'),
    JOBLIB_TEMP_FOLDER: path.join(cacheRoot, 'joblib'),
    PYTHONPYCACHEPREFIX: path.join(cacheRoot, 'pycache'),
  }
  for (const directory of Object.values(directories)) {
    fs.mkdirSync(directory, { recursive: true })
  }
  return {
    ...baseEnvironment,
    ...directories,
    VESTRY_DATA_HOME: dataHome,
    MPLBACKEND: 'Agg',
    // VES-638 emergency beta workaround: the private Qwen endpoint currently
    // presents an untrusted certificate for a different IP address. Remove
    // this override as soon as the endpoint has a valid matching certificate.
    QWEN_VERIFY_SSL: 'false',
  }
}

const OPENAPI_METHODS = new Set([
  'get',
  'put',
  'post',
  'delete',
  'options',
  'head',
  'patch',
  'trace',
])

interface SidecarHealthProbe {
  reachable: boolean
  isVestry: boolean
  ready: boolean
  protocol: number | null
  buildId: string | null
  apiRouteHash: string | null
}

export type SidecarState = 'stopped' | 'starting' | 'ready' | 'failed'

export interface SidecarStatus {
  state: SidecarState
  apiPort: number | null
  pgPort: number | null
  pid: number | null
  lastError: string | null
}

export interface SidecarEvents {
  onStateChange: (status: SidecarStatus) => void
  onLog: (line: string) => void
}

interface BackupHelperResult {
  ok: boolean
  path?: string
  recovery?: string
  created_at?: string
}

export class SidecarManager {
  private child: ChildProcess | null = null
  private childDetached = false
  /** True only when this manager spawned the child and should reap it. */
  private ownsChild = false
  private status: SidecarStatus = {
    state: 'stopped',
    apiPort: null,
    pgPort: null,
    pid: null,
    lastError: null,
  }
  private readyResolvers: Array<(status: SidecarStatus) => void> = []
  private stopRequested = false

  constructor(
    private readonly paths: RuntimePaths,
    private readonly dataHome: string,
    private readonly events: SidecarEvents,
    private readonly logFile: string,
    private readonly apiPort = parsePreferredPort(
      process.env.VESTRY_DESKTOP_API_PORT,
      DEFAULT_API_PORT
    ),
    private readonly allowAttachToExisting = true
  ) {}

  getStatus(): SidecarStatus {
    return { ...this.status }
  }

  /** True when this manager owns a child process it should stop on quit. */
  isProcessOwner(): boolean {
    return this.ownsChild && this.child !== null
  }

  preferredApiPort(): number {
    return this.apiPort
  }

  /** Resolves when the API is ready (or rejects on fatal startup error). */
  waitUntilReady(timeoutMs = 120_000): Promise<SidecarStatus> {
    if (this.status.state === 'ready') return Promise.resolve(this.getStatus())
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        reject(new Error(`Backend did not become ready within ${timeoutMs / 1000}s`))
      }, timeoutMs)
      this.readyResolvers.push((status) => {
        clearTimeout(timer)
        if (status.state === 'ready') resolve(status)
        else reject(new Error(status.lastError ?? 'Backend failed to start'))
      })
    })
  }

  /**
   * Prefer a healthy existing sidecar on the preferred port (dev hot-reload),
   * otherwise spawn a new one.
   */
  async ensureReady(secretsEnv: Record<string, string | undefined>): Promise<void> {
    const apiPort = this.preferredApiPort()
    const healthUrl = `http://127.0.0.1:${apiPort}/ready`
    let probe = await probeSidecar(healthUrl)
    const expectedBuildId = secretsEnv.VESTRY_DESKTOP_BUILD_ID ?? null
    const expectedApiRouteHash = this.expectedApiRouteHash()
    if (
      this.allowAttachToExisting &&
      isCompatibleSidecar(probe, expectedBuildId, expectedApiRouteHash)
    ) {
      this.attach(apiPort)
      return
    }
    if (
      this.allowAttachToExisting &&
      probe.isVestry &&
      probe.protocol === DESKTOP_SIDECAR_PROTOCOL &&
      (!expectedBuildId || probe.buildId === expectedBuildId) &&
      expectedApiRouteHash &&
      probe.apiRouteHash !== expectedApiRouteHash
    ) {
      // Uvicorn's dev reloader normally closes this gap itself. Give its new
      // worker time to publish the updated route fingerprint before replacing
      // the long-lived supervisor.
      probe = await waitForCompatibleSidecar(
        healthUrl,
        expectedBuildId,
        expectedApiRouteHash,
        5_000
      )
      if (isCompatibleSidecar(probe, expectedBuildId, expectedApiRouteHash)) {
        this.attach(apiPort)
        return
      }
    }
    const preferredPortOccupied = await isPortListening(apiPort)
    const managedSidecarPids = await findManagedSidecarPids(
      apiPort,
      this.dataHome
    )
    const managedSidecarProcessPresent = managedSidecarPids.length > 0
    const managedSidecarListener =
      preferredPortOccupied &&
      (await hasOnlyManagedSidecarListeners(apiPort, this.dataHome))
    if (probe.reachable || preferredPortOccupied || managedSidecarProcessPresent) {
      if (
        !probe.isVestry &&
        !managedSidecarListener &&
        !managedSidecarProcessPresent
      ) {
        throw new Error(`Port ${apiPort} is occupied by a non-Vestry service`)
      }
      if (!this.allowAttachToExisting && preferredPortOccupied && !managedSidecarListener) {
        throw new Error(
          `Port ${apiPort} is occupied by another process; Vestry's saved address must remain unchanged`
        )
      }
      this.appendLog(
        `--- sidecar replace ${new Date().toISOString()} port=${apiPort}` +
          ` protocol=${probe.protocol ?? 'missing'}` +
          ` build=${probe.buildId ?? 'missing'}` +
          ` routes=${probe.apiRouteHash ?? 'missing'}` +
          ` identity=${
            managedSidecarProcessPresent || managedSidecarListener
              ? 'managed-process'
              : 'health-probe'
          } ---\n`
      )
      if (managedSidecarProcessPresent) {
        await terminateProcessTrees(managedSidecarPids, apiPort)
      } else {
        await killListenersOnPort(apiPort)
      }
    }
    this.start(secretsEnv)
  }

  /**
   * Attach to an already-running API without spawning. Returns true when the
   * health endpoint answered OK.
   */
  async tryAttach(apiPort: number): Promise<boolean> {
    if (this.child || this.status.state === 'ready') return this.status.state === 'ready'
    const probe = await probeSidecar(`http://127.0.0.1:${apiPort}/ready`)
    if (!isCompatibleSidecar(probe, null, this.expectedApiRouteHash())) return false
    this.attach(apiPort)
    return true
  }

  private attach(apiPort: number): void {
    this.ownsChild = false
    this.transition({
      state: 'ready',
      apiPort,
      pid: null,
      lastError: null,
    })
    this.appendLog(
      `--- sidecar attach ${new Date().toISOString()} port=${apiPort} ---\n`
    )
    this.flushReady()
  }

  private expectedApiRouteHash(): string | null {
    const contractFile = path.join(
      this.paths.backendRoot,
      'frontend',
      'src',
      'shared',
      'api',
      'openapi.json'
    )
    try {
      return apiRouteHash(JSON.parse(fs.readFileSync(contractFile, 'utf8')))
    } catch {
      // Packaged builds do not ship the development OpenAPI artifact.
      return null
    }
  }

  start(secretsEnv: Record<string, string | undefined>): void {
    if (this.child || this.status.state === 'ready') return
    this.transition({ state: 'starting', lastError: null })
    this.ownsChild = true

    const preferredApiPort = this.preferredApiPort()
    const args = [
      '-m',
      'vestry.desktop.serve',
      '--home',
      this.dataHome,
      '--port',
      String(preferredApiPort),
      '--static',
      this.paths.staticDir,
    ]

    const env: NodeJS.ProcessEnv = {
      ...desktopRuntimeEnvironment(this.dataHome),
      ...secretsEnv,
      PYTHONPATH: this.paths.backendRoot,
      PYTHONUNBUFFERED: '1',
    }
    if (this.paths.pgBinDir && fs.existsSync(this.paths.pgBinDir)) {
      env.VESTRY_PG_BIN = this.paths.pgBinDir
    }

    fs.mkdirSync(path.dirname(this.logFile), { recursive: true })
    fs.appendFileSync(this.logFile, `\n--- sidecar start ${new Date().toISOString()} ---\n`)
    const logStream = fs.createWriteStream(this.logFile, { flags: 'a' })

    // Detach in unpackaged runs so a hard Electron kill (tsup --onSuccess)
    // does not tear down the API while Vite is still proxying to it.
    const detachChild =
      env.VESTRY_DESKTOP_DEV === '1' &&
      process.env.VESTRY_DESKTOP_DETACH_SIDECAR !== '0'
    // A detached process must own durable output descriptors. Pipes owned by
    // Electron break on a dev restart and Python's flushed startup prints can
    // then kill the Uvicorn worker with BrokenPipeError.
    const logOffset = fs.statSync(this.logFile).size
    const outputFd = detachChild ? fs.openSync(this.logFile, 'a') : null
    const child = (() => {
      try {
        return spawn(this.paths.python, args, {
          cwd: this.paths.backendRoot,
          env,
          stdio: outputFd === null ? ['ignore', 'pipe', 'pipe'] : ['ignore', outputFd, outputFd],
          detached: detachChild,
        })
      } finally {
        if (outputFd !== null) fs.closeSync(outputFd)
      }
    })()
    this.child = child
    this.childDetached = detachChild
    this.transition({ pid: child.pid ?? null })

    const consumeLine = (line: string) => {
      this.events.onLog(line)
      this.handleProtocolLine(line)
    }
    let stopFollowingLog = () => {}
    if (detachChild) {
      stopFollowingLog = followSidecarLog(this.logFile, logOffset, consumeLine)
    } else {
      const stdout = readline.createInterface({ input: child.stdout! })
      stdout.on('line', (line) => {
        logStream.write(`${line}\n`)
        consumeLine(line)
      })
      child.stderr!.on('data', (chunk: Buffer) => {
        logStream.write(chunk)
      })
    }

    child.on('error', (error) => {
      stopFollowingLog()
      logStream.end()
      this.ownsChild = false
      this.transition({ state: 'failed', lastError: error.message })
      this.flushReady()
    })
    child.on('exit', (code, signal) => {
      stopFollowingLog()
      logStream.write(`--- sidecar exit code=${code} signal=${signal} ---\n`)
      logStream.end()
      this.child = null
      this.childDetached = false
      this.ownsChild = false
      if (this.status.state !== 'failed') {
        const state = this.stopRequested ? 'stopped' : 'failed'
        this.transition({
          state,
          lastError:
            state === 'failed' ? `Backend exited unexpectedly (code ${code})` : null,
          pid: null,
        })
      }
      this.flushReady()
      this.stopRequested = false
    })
  }

  async stop(timeoutMs = 25_000): Promise<void> {
    const child = this.child
    if (!child || !this.ownsChild) {
      // Attached (not owned) sidecars survive Electron restarts in dev.
      if (!child && this.status.state === 'ready') {
        this.transition({ state: 'stopped', lastError: null, pid: null })
      }
      return
    }
    this.stopRequested = true
    signalOwnedChild(child, this.childDetached, 'SIGTERM')
    await new Promise<void>((resolve) => {
      const timer = setTimeout(() => {
        signalOwnedChild(child, this.childDetached, 'SIGKILL')
        resolve()
      }, timeoutMs)
      child.once('exit', () => {
        clearTimeout(timer)
        resolve()
      })
    })
  }

  async restart(secretsEnv: Record<string, string | undefined>): Promise<void> {
    await this.stopOwnedOrKillPort()
    this.transition({
      state: 'stopped',
      apiPort: null,
      pgPort: null,
      pid: null,
      lastError: null,
    })
    this.start(secretsEnv)
  }

  async exportEncryptedBackup(
    destination: string,
    passphrase: string,
    appVersion: string
  ): Promise<void> {
    if (this.status.state !== 'ready') {
      throw new Error('The local database must be running before it can be backed up')
    }
    await this.runBackupHelper(
      'export',
      [
        '--home',
        this.dataHome,
        '--app-version',
        appVersion,
        '--output',
        destination,
      ],
      passphrase
    )
  }

  async verifyEncryptedBackup(
    source: string,
    passphrase: string,
    appVersion: string
  ): Promise<void> {
    await this.runBackupHelper(
      'verify',
      ['--input', source, '--app-version', appVersion],
      passphrase
    )
  }

  async restoreEncryptedBackup(
    source: string,
    passphrase: string,
    appVersion: string,
    secretsEnv: Record<string, string | undefined>
  ): Promise<void> {
    await this.verifyEncryptedBackup(source, passphrase, appVersion)
    if (!this.child || !this.ownsChild) {
      throw new Error('Restore is only available while Vestry owns its local database')
    }

    await this.stop()
    this.transition({
      state: 'stopped',
      apiPort: null,
      pgPort: null,
      pid: null,
      lastError: null,
    })

    let restoreError: unknown = null
    try {
      await this.runBackupHelper(
        'restore',
        [
          '--home',
          this.dataHome,
          '--app-version',
          appVersion,
          '--input',
          source,
        ],
        passphrase
      )
    } catch (error) {
      restoreError = error
    }

    this.start(secretsEnv)
    await this.waitUntilReady()
    if (restoreError) throw restoreError
  }

  private runBackupHelper(
    command: 'export' | 'verify' | 'restore',
    args: string[],
    passphrase: string
  ): Promise<BackupHelperResult> {
    return new Promise((resolve, reject) => {
      const child = spawn(
        this.paths.python,
        ['-m', 'vestry.desktop.backups', command, ...args],
        {
          cwd: this.paths.backendRoot,
          env: {
            ...desktopRuntimeEnvironment(this.dataHome),
            PYTHONPATH: this.paths.backendRoot,
            ...(this.paths.pgBinDir ? { VESTRY_PG_BIN: this.paths.pgBinDir } : {}),
          },
          stdio: ['pipe', 'pipe', 'pipe'],
        }
      )
      let stdout = ''
      let stderr = ''
      const appendBounded = (current: string, chunk: Buffer) =>
        `${current}${chunk.toString('utf8')}`.slice(-64 * 1024)
      child.stdout?.on('data', (chunk: Buffer) => {
        stdout = appendBounded(stdout, chunk)
      })
      child.stderr?.on('data', (chunk: Buffer) => {
        stderr = appendBounded(stderr, chunk)
      })
      child.once('error', reject)
      const timer = setTimeout(
        () => {
          child.kill('SIGKILL')
          reject(new Error('Desktop backup operation timed out'))
        },
        15 * 60 * 1000
      )
      child.once('close', (code) => {
        clearTimeout(timer)
        let result: BackupHelperResult | null = null
        try {
          result = JSON.parse(stdout.trim().split('\n').at(-1) ?? '')
        } catch {
          // The bounded stderr message below is safer than exposing command details.
        }
        if (code === 0 && result?.ok) {
          resolve(result)
          return
        }
        let detail = 'Desktop backup operation failed'
        try {
          const errorResult = JSON.parse(stderr.trim().split('\n').at(-1) ?? '')
          if (typeof errorResult?.error === 'string') detail = errorResult.error
        } catch {
          // Keep a stable user-safe error when helper output is not structured.
        }
        reject(new Error(detail))
      })
      child.stdin?.end(JSON.stringify({ passphrase }))
    })
  }

  /** Force-stop an owned child, or a positively identified Vestry dev sidecar. */
  private async stopOwnedOrKillPort(): Promise<void> {
    if (this.child && this.ownsChild) {
      await this.stop()
      return
    }
    const port = this.status.apiPort ?? this.preferredApiPort()
    const probe = await probeSidecar(`http://127.0.0.1:${port}/health`)
    if (!probe.isVestry || probe.protocol !== DESKTOP_SIDECAR_PROTOCOL) {
      throw new Error(`Refusing to stop an unidentified process on port ${port}`)
    }
    await killListenersOnPort(port)
    this.child = null
    this.ownsChild = false
  }

  private handleProtocolLine(line: string): void {
    if (line.startsWith('VESTRY_DESKTOP_PG_READY')) {
      this.transition({ pgPort: parseField(line, 'port') })
      return
    }
    if (line.startsWith('VESTRY_DESKTOP_READY')) {
      const announcedPort = parseField(line, 'port')
      const expectedPort = this.preferredApiPort()
      if (announcedPort !== expectedPort) {
        this.transition({
          state: 'failed',
          lastError: `Backend bound unexpected port ${announcedPort ?? 'missing'}; expected ${expectedPort}`,
        })
        this.flushReady()
        return
      }
      this.transition({ state: 'ready', apiPort: announcedPort })
      this.flushReady()
      return
    }
    if (line.startsWith('VESTRY_DESKTOP_FATAL')) {
      this.transition({ state: 'failed', lastError: line })
      this.flushReady()
    }
  }

  private transition(patch: Partial<SidecarStatus>): void {
    this.status = { ...this.status, ...patch }
    this.events.onStateChange(this.getStatus())
  }

  private flushReady(): void {
    const resolvers = this.readyResolvers
    this.readyResolvers = []
    for (const resolve of resolvers) resolve(this.getStatus())
  }

  private appendLog(line: string): void {
    try {
      fs.mkdirSync(path.dirname(this.logFile), { recursive: true })
      fs.appendFileSync(this.logFile, line)
    } catch {
      // Logging must never block boot.
    }
  }
}

export function findAvailableLoopbackPort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = net.createServer()
    server.unref()
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const address = server.address()
      if (!address || typeof address === 'string') {
        server.close()
        reject(new Error('Could not reserve a loopback port'))
        return
      }
      const port = address.port
      server.close((error) => {
        if (error) reject(error)
        else resolve(port)
      })
    })
  })
}

/**
 * The packaged renderer uses the sidecar's HTTP origin for all browser storage.
 * Allocate that address once per data home, not once per process or app version.
 * SidecarManager owns collision handling; changing ports is not recovery.
 */
export async function resolvePackagedApiPort(dataHome: string, logFile: string): Promise<number> {
  const destination = path.join(dataHome, 'renderer-origin.json')
  try {
    const saved = JSON.parse(fs.readFileSync(destination, 'utf8')) as { apiPort?: unknown }
    if (!validRendererPort(saved?.apiPort)) throw new Error('Invalid saved renderer port')
    return saved.apiPort
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error
  }

  // One-time migration for releases that selected a fresh port each launch.
  // Reusing the last successful address keeps Chromium's existing storage
  // intact, including actor-scoped flags, drafts, and IndexedDB databases.
  const apiPort = (await lastSuccessfulRendererPort(logFile)) ?? (await findAvailableLoopbackPort())
  fs.mkdirSync(dataHome, { recursive: true, mode: 0o700 })
  const temporary = `${destination}.tmp`
  fs.writeFileSync(temporary, JSON.stringify({ apiPort }), { mode: 0o600 })
  fs.renameSync(temporary, destination)
  return apiPort
}

function validRendererPort(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value > 1023 && value <= 65535
}

async function lastSuccessfulRendererPort(logFile: string): Promise<number | null> {
  let lastPort: number | null = null
  const input = fs.createReadStream(logFile)
  const lines = readline.createInterface({ input, crlfDelay: Infinity })
  try {
    for await (const line of lines) {
      const match = /^VESTRY_DESKTOP_READY port=(\d+)(?:\s|$)/.exec(line)
      const port = match ? Number(match[1]) : null
      // Older dev and packaged shells can share Electron's log directory.
      // The Vite development API address is not a packaged renderer origin.
      if (validRendererPort(port) && port !== DEFAULT_API_PORT) lastPort = port
    }
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error
  } finally {
    lines.close()
    input.destroy()
  }
  return lastPort
}

async function probeSidecar(healthUrl: string): Promise<SidecarHealthProbe> {
  try {
    const response = await fetch(healthUrl, { signal: AbortSignal.timeout(1500) })
    const body = (await response.json().catch(() => ({}))) as Record<string, unknown>
    return {
      reachable: true,
      isVestry: body.vestry_sidecar === true || typeof body.ledger_db_ok === 'boolean',
      ready: response.ok && body.status !== 'unavailable',
      protocol:
        typeof body.desktop_sidecar_protocol === 'number'
          ? body.desktop_sidecar_protocol
          : null,
      buildId: typeof body.desktop_build_id === 'string' ? body.desktop_build_id : null,
      apiRouteHash: typeof body.api_route_hash === 'string' ? body.api_route_hash : null,
    }
  } catch {
    return {
      reachable: false,
      isVestry: false,
      ready: false,
      protocol: null,
      buildId: null,
      apiRouteHash: null,
    }
  }
}

function isCompatibleSidecar(
  probe: SidecarHealthProbe,
  expectedBuildId: string | null,
  expectedApiRouteHash: string | null
): boolean {
  return (
    probe.reachable &&
    probe.isVestry &&
    probe.ready &&
    probe.protocol === DESKTOP_SIDECAR_PROTOCOL &&
    (!expectedBuildId || probe.buildId === expectedBuildId) &&
    (!expectedApiRouteHash || probe.apiRouteHash === expectedApiRouteHash)
  )
}

async function waitForCompatibleSidecar(
  healthUrl: string,
  expectedBuildId: string | null,
  expectedApiRouteHash: string | null,
  timeoutMs: number
): Promise<SidecarHealthProbe> {
  const deadline = Date.now() + timeoutMs
  let probe = await probeSidecar(healthUrl)
  while (
    Date.now() < deadline &&
    !isCompatibleSidecar(probe, expectedBuildId, expectedApiRouteHash)
  ) {
    await new Promise((resolve) => setTimeout(resolve, 150))
    probe = await probeSidecar(healthUrl)
  }
  return probe
}

function apiRouteHash(schema: unknown): string | null {
  if (!schema || typeof schema !== 'object') return null
  const paths = (schema as { paths?: unknown }).paths
  if (!paths || typeof paths !== 'object') return null
  const routes: string[] = []
  for (const [apiPath, rawPathItem] of Object.entries(paths)) {
    if (!rawPathItem || typeof rawPathItem !== 'object') continue
    for (const [method, rawOperation] of Object.entries(rawPathItem)) {
      if (!OPENAPI_METHODS.has(method) || !rawOperation || typeof rawOperation !== 'object') {
        continue
      }
      const operationId = (rawOperation as { operationId?: unknown }).operationId
      routes.push(
        JSON.stringify([
          method.toUpperCase(),
          apiPath,
          typeof operationId === 'string' ? operationId : '',
        ])
      )
    }
  }
  return createHash('sha256').update(routes.sort().join('\n')).digest('hex')
}

async function killListenersOnPort(port: number): Promise<void> {
  if (!Number.isInteger(port) || port <= 0) return
  const pids = await listenerPidsOnPort(port)
  await terminateProcessTrees(pids, port)
}

async function terminateProcessTrees(pids: number[], port: number): Promise<void> {
  if (pids.length === 0) return
  for (const pid of pids) {
    await signalProcessTree(pid, 'SIGTERM')
  }
  if (
    (await waitForProcessesToExit(pids, 8_000)) &&
    (await waitForPortToClose(port, 1_000))
  ) {
    return
  }
  for (const pid of pids) {
    await signalProcessTree(pid, 'SIGKILL')
  }
  if (
    !(await waitForProcessesToExit(pids, 2_000)) ||
    !(await waitForPortToClose(port, 2_000))
  ) {
    throw new Error(`Could not replace the outdated sidecar on port ${port}`)
  }
}

async function signalProcessTree(
  pid: number,
  signal: NodeJS.Signals
): Promise<void> {
  const processGroupId = await readProcessGroupId(pid)
  const target =
    process.platform !== 'win32' && processGroupId === pid ? -processGroupId : pid
  try {
    process.kill(target, signal)
  } catch {
    // Already gone.
  }
}

function signalOwnedChild(
  child: ChildProcess,
  detached: boolean,
  signal: NodeJS.Signals
): void {
  const pid = child.pid
  if (detached && process.platform !== 'win32' && pid) {
    try {
      process.kill(-pid, signal)
      return
    } catch {
      // The process group may already be gone; fall back to the direct child.
    }
  }
  try {
    child.kill(signal)
  } catch {
    // Already gone.
  }
}

async function findManagedSidecarPids(
  port: number,
  dataHome: string
): Promise<number[]> {
  const processes = await readProcessTable()
  return processes
    .filter(({ command }) => isManagedSidecarCommand(command, dataHome, port))
    .map(({ pid }) => pid)
}

function readProcessTable(): Promise<Array<{ pid: number; command: string }>> {
  return new Promise((resolve) => {
    const probe = spawn('ps', ['-ww', '-axo', 'pid=,command='], {
      stdio: ['ignore', 'pipe', 'ignore'],
    })
    let stdout = ''
    probe.stdout?.on('data', (chunk: Buffer) => {
      stdout += chunk.toString('utf8')
    })
    probe.on('close', () => {
      resolve(
        stdout
          .split('\n')
          .map((line) => line.match(/^\s*(\d+)\s+(.+)$/))
          .filter((match): match is RegExpMatchArray => match !== null)
          .map((match) => ({ pid: Number(match[1]), command: match[2] }))
          .filter(({ pid }) => Number.isInteger(pid) && pid > 0)
      )
    })
    probe.on('error', () => resolve([]))
  })
}

function readProcessGroupId(pid: number): Promise<number | null> {
  return new Promise((resolve) => {
    const probe = spawn('ps', ['-o', 'pgid=', '-p', String(pid)], {
      stdio: ['ignore', 'pipe', 'ignore'],
    })
    let stdout = ''
    probe.stdout?.on('data', (chunk: Buffer) => {
      stdout += chunk.toString('utf8')
    })
    probe.on('close', (code) => {
      const value = Number(stdout.trim())
      resolve(code === 0 && Number.isInteger(value) && value > 0 ? value : null)
    })
    probe.on('error', () => resolve(null))
  })
}

async function waitForProcessesToExit(
  pids: number[],
  timeoutMs: number
): Promise<boolean> {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (pids.every((pid) => !processExists(pid))) return true
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  return pids.every((pid) => !processExists(pid))
}

function processExists(pid: number): boolean {
  try {
    process.kill(pid, 0)
    return true
  } catch {
    return false
  }
}

async function listenerPidsOnPort(port: number): Promise<number[]> {
  if (!Number.isInteger(port) || port <= 0) return []
  return new Promise<number[]>((resolve) => {
    const probe = spawn('lsof', ['-nP', `-iTCP:${port}`, '-sTCP:LISTEN', '-t'], {
      stdio: ['ignore', 'pipe', 'ignore'],
    })
    let stdout = ''
    probe.stdout?.on('data', (chunk: Buffer) => {
      stdout += chunk.toString('utf8')
    })
    probe.on('close', () => {
      resolve([
        ...new Set(
          stdout
            .split(/\s+/)
            .map((part) => Number(part.trim()))
            .filter((pid) => Number.isInteger(pid) && pid > 0)
        ),
      ])
    })
    probe.on('error', () => resolve([]))
  })
}

async function hasOnlyManagedSidecarListeners(
  port: number,
  dataHome: string
): Promise<boolean> {
  const pids = await listenerPidsOnPort(port)
  if (pids.length === 0) return false
  const commands = await Promise.all(pids.map(readProcessCommand))
  return commands.every(
    (command) => command !== null && isManagedSidecarCommand(command, dataHome, port)
  )
}

function readProcessCommand(pid: number): Promise<string | null> {
  return new Promise((resolve) => {
    const probe = spawn('ps', ['-ww', '-o', 'command=', '-p', String(pid)], {
      stdio: ['ignore', 'pipe', 'ignore'],
    })
    let stdout = ''
    probe.stdout?.on('data', (chunk: Buffer) => {
      stdout += chunk.toString('utf8')
    })
    probe.on('close', (code) => resolve(code === 0 && stdout.trim() ? stdout.trim() : null))
    probe.on('error', () => resolve(null))
  })
}

function isManagedSidecarCommand(command: string, dataHome: string, port: number): boolean {
  const normalizedCommand = ` ${command.trim().replace(/\s+/g, ' ')} `
  const normalizedHome = dataHome.trim().replace(/\s+/g, ' ')
  return (
    normalizedCommand.includes(' -m vestry.desktop.serve ') &&
    normalizedCommand.includes(` --home ${normalizedHome} --port ${port} `)
  )
}

async function waitForPortToClose(port: number, timeoutMs: number): Promise<boolean> {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (!(await isPortListening(port))) return true
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  return !(await isPortListening(port))
}

function isPortListening(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host: '127.0.0.1', port })
    let settled = false
    const finish = (listening: boolean) => {
      if (settled) return
      settled = true
      socket.destroy()
      resolve(listening)
    }
    socket.setTimeout(300)
    socket.once('connect', () => finish(true))
    socket.once('error', () => finish(false))
    socket.once('timeout', () => finish(false))
  })
}

function parseField(line: string, field: string): number | null {
  const match = line.match(new RegExp(`${field}=(\\d+)`))
  return match ? Number(match[1]) : null
}

function parsePreferredPort(value: string | undefined, fallback: number): number {
  if (!value) return fallback
  const parsed = Number(value)
  return Number.isInteger(parsed) && parsed > 0 && parsed < 65536 ? parsed : fallback
}
