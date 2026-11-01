import { type ChildProcess, spawn, spawnSync } from 'node:child_process'
import * as fs from 'node:fs'
import * as http from 'node:http'
import * as net from 'node:net'
import * as path from 'node:path'
import * as readline from 'node:readline'
import { StringDecoder } from 'node:string_decoder'
import type { RuntimePaths } from './paths'
import { DESKTOP_BACKUP_STAGES, type DesktopBackupStage } from '../../packages/runtime-contracts/src/desktop-backup'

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

export function readSidecarLog(logFile: string): Buffer | null {
  let fd: number | null = null
  try {
    fd = fs.openSync(logFile, 'r')
    const size = fs.fstatSync(fd).size
    const bytes = Math.min(size, 1024 * 1024)
    const buffer = Buffer.alloc(bytes)
    const read = fs.readSync(fd, buffer, 0, bytes, size - bytes)
    return buffer.subarray(0, read)
  } catch {
    return null
  } finally {
    if (fd !== null) fs.closeSync(fd)
  }
}
const OWNED_PROCESS_GROUP_KILL_WAIT_MS = 2_000
const MACOS_SESSION_QUERY_TIMEOUT_MS = 1_000
// Darwin's `ps sess` value is not the POSIX session ID and becomes zero after
// the session leader exits. The fixed bundled interpreter exposes getsid(2),
// while `/bin/ps` supplies the live PID/PGID table without consulting PATH.
const MACOS_SESSION_PROCESS_GROUP_QUERY = `
import os
import subprocess
import sys

session_id = int(sys.argv[1])
process_table = subprocess.run(
    ["/bin/ps", "-axo", "pid=,pgid="],
    check=True,
    capture_output=True,
    text=True,
).stdout
process_group_ids = set()
for row in process_table.splitlines():
    fields = row.split()
    if len(fields) != 2:
        continue
    try:
        process_id, process_group_id = map(int, fields)
        if process_group_id > 0 and os.getsid(process_id) == session_id:
            process_group_ids.add(process_group_id)
    except OSError:
        continue
for process_group_id in sorted(process_group_ids):
    print(process_group_id)
`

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
    VESTRY_ANALYSIS_WORKSPACE_ROOT: path.join(dataHome, 'analysis-workspaces'),
    VESTRY_AUTOMATION_ROOT: path.join(dataHome, 'automations'),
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
  }
}

interface SidecarHealthProbe {
  reachable: boolean
  isVestry: boolean
  ready: boolean
  protocol: number | null
  buildId: string | null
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
  private ownedProcessGroupId: number | null = null
  private ownedSessionId: number | null = null
  private readonly stopRequestedChildren = new WeakSet<ChildProcess>()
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
  private restartPromise: Promise<void> | null = null

  constructor(
    private readonly paths: RuntimePaths,
    private readonly dataHome: string,
    private readonly events: SidecarEvents,
    private readonly logFile: string,
    private readonly apiPort = parsePreferredPort(
      process.env.VESTRY_DESKTOP_API_PORT,
      DEFAULT_API_PORT
    ),
    private readonly allowAttachToExisting = true,
    private readonly socketPath?: string
  ) {}

  getStatus(): SidecarStatus {
    return { ...this.status }
  }

  /** True while this manager owns a backend process tree it must reap. */
  isProcessOwner(): boolean {
    return (
      (this.ownsChild && this.child !== null) ||
      this.ownedProcessGroupId !== null ||
      this.ownedSessionId !== null
    )
  }

  preferredApiPort(): number {
    return this.apiPort
  }

  /** Resolves when the API is ready (or rejects on fatal startup error). */
  waitUntilReady(timeoutMs?: number): Promise<SidecarStatus> {
    if (this.status.state === 'ready') return Promise.resolve(this.getStatus())
    if (this.status.state === 'failed') return Promise.reject(new Error(this.status.lastError ?? 'Backend failed to start'))
    return new Promise((resolve, reject) => {
      const timer = timeoutMs === undefined ? undefined : setTimeout(() => {
        this.readyResolvers = this.readyResolvers.filter((resolver) => resolver !== finish)
        reject(new Error(`Backend did not become ready within ${timeoutMs / 1000}s`))
      }, timeoutMs)
      const finish = (status: SidecarStatus) => {
        if (timer !== undefined) clearTimeout(timer)
        if (status.state === 'ready') resolve(status)
        else reject(new Error(status.lastError ?? 'Backend failed to start'))
      }
      this.readyResolvers.push(finish)
    })
  }

  /**
   * Prefer a healthy existing sidecar on the preferred port (dev hot-reload),
   * otherwise spawn a new one.
   */
  async ensureReady(secretsEnv: Record<string, string | undefined>): Promise<void> {
    const apiPort = this.preferredApiPort()
    const healthUrl = `http://127.0.0.1:${apiPort}/ready`
    const probe = await probeSidecar(healthUrl, this.socketPath)
    const expectedBuildId = secretsEnv.VESTRY_DESKTOP_BUILD_ID ?? null
    if (
      this.allowAttachToExisting &&
      isCompatibleSidecar(probe, expectedBuildId)
    ) {
      this.attach(apiPort)
      return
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
    let ownedRendererListener = false
    if (this.socketPath && preferredPortOccupied && !managedSidecarListener) {
      const listeners = await listenerPidsOnPort(apiPort)
      if (listeners.some(pid => pid !== process.pid)) {
        throw new Error(`Port ${apiPort} is occupied by another process; Vestry's saved address must remain unchanged`)
      }
      ownedRendererListener = listeners.length > 0
    }
    if (probe.reachable || (preferredPortOccupied && !ownedRendererListener) || managedSidecarProcessPresent) {
      if (
        !probe.isVestry &&
        !managedSidecarListener &&
        !managedSidecarProcessPresent
      ) {
        throw new Error(`Port ${apiPort} is occupied by a non-Vestry service`)
      }
      if (!this.allowAttachToExisting && preferredPortOccupied && !managedSidecarListener && !ownedRendererListener) {
        throw new Error(
          `Port ${apiPort} is occupied by another process; Vestry's saved address must remain unchanged`
        )
      }
      this.appendLog(
        `--- sidecar replace ${new Date().toISOString()} port=${apiPort}` +
          ` protocol=${probe.protocol ?? 'missing'}` +
          ` build=${probe.buildId ?? 'missing'}` +
          ` identity=${
            managedSidecarProcessPresent || managedSidecarListener
              ? 'managed-process'
              : 'health-probe'
          } ---\n`
      )
      if (this.socketPath && managedSidecarProcessPresent) {
        // Python owns its session and Unix socket; Electron owns the TCP host.
        // A backend replacement must neither wait for nor stop that host.
        for (const pid of managedSidecarPids) await terminateOwnedSession(this.paths.python, pid, 10_000)
      } else if (this.socketPath && !managedSidecarListener) {
        throw new Error('Refusing to replace an unidentified backend socket owner')
      } else if (managedSidecarProcessPresent) {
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
    const probe = await probeSidecar(`http://127.0.0.1:${apiPort}/ready`, this.socketPath)
    if (!isCompatibleSidecar(probe, null)) return false
    this.attach(apiPort)
    return true
  }

  private attach(apiPort: number): void {
    this.ownsChild = false
    this.ownedProcessGroupId = null
    this.ownedSessionId = null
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
      ...(this.socketPath ? ['--no-spa'] : []),
    ]

    const env: NodeJS.ProcessEnv = {
      ...desktopRuntimeEnvironment(this.dataHome),
      ...secretsEnv,
      PYTHONPATH: this.paths.backendRoot,
      PYTHONUNBUFFERED: '1',
      ...(this.socketPath ? { VESTRY_DESKTOP_SOCKET: this.socketPath } : {}),
    }
    if (this.paths.pgBinDir && fs.existsSync(this.paths.pgBinDir)) {
      env.VESTRY_PG_BIN = this.paths.pgBinDir
    }

    // Packaged backends keep fd 0 as a parent-liveness pipe. The kernel closes
    // its only writer even when Electron is killed before JavaScript teardown,
    // allowing the backend to enter its normal bounded shutdown path on EOF.
    // Dev hot reload intentionally keeps the long-lived detached backend.
    const parentPipeEnabled = env.VESTRY_DESKTOP_DEV !== '1'
    if (parentPipeEnabled) env.VESTRY_DESKTOP_PARENT_PIPE = '1'
    else delete env.VESTRY_DESKTOP_PARENT_PIPE

    fs.mkdirSync(path.dirname(this.logFile), { recursive: true })
    fs.appendFileSync(this.logFile, `\n--- sidecar start ${new Date().toISOString()} ---\n`)
    const logStream = fs.createWriteStream(this.logFile, { flags: 'a' })

    // Every packaged backend owns a session. Electron can therefore terminate
    // every process group in the local runtime, including independent analysis
    // groups. Development keeps its existing opt-out because tsup restarts
    // intentionally reuse the detached backend while Vite remains alive.
    const detachChild =
      env.VESTRY_DESKTOP_DEV !== '1' ||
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
          stdio: outputFd === null ? [parentPipeEnabled ? 'pipe' : 'ignore', 'pipe', 'pipe'] : [parentPipeEnabled ? 'pipe' : 'ignore', outputFd, outputFd],
          detached: detachChild,
        })
      } finally {
        if (outputFd !== null) fs.closeSync(outputFd)
      }
    })()
    this.child = child
    this.childDetached = detachChild
    this.ownedProcessGroupId =
      detachChild && process.platform !== 'win32' ? (child.pid ?? null) : null
    this.ownedSessionId =
      detachChild && process.platform === 'darwin' ? (child.pid ?? null) : null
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

    child.stdin?.on('error', () => {
      // Parent-liveness pipe may close before the child exit event.
    })

    child.on('error', (error) => {
      if (this.child !== child) return
      stopFollowingLog()
      logStream.end()
      this.ownsChild = false
      this.ownedProcessGroupId = null
      this.ownedSessionId = null
      this.transition({ state: 'failed', lastError: error.message })
      this.flushReady()
    })
    const childPid = child.pid ?? null
    child.on('exit', (code, signal) => {
      stopFollowingLog()
      const isCurrentChild = this.child === child
      const stopRequested = this.stopRequestedChildren.has(child)
      const unexpectedOwnedRuntimeExit =
        !stopRequested && detachChild && childPid !== null
      logStream.write(`--- sidecar exit code=${code} signal=${signal} ---\n`)
      logStream.end()
      if (isCurrentChild) {
        this.child = null
        this.childDetached = false
        this.ownsChild = false
        if (this.status.state !== 'failed') {
          const state = stopRequested ? 'stopped' : 'failed'
          this.transition({
            state,
            lastError:
              state === 'failed'
                ? `Backend exited unexpectedly (code ${code}, signal ${signal ?? 'none'})`
                : null,
            pid: null,
          })
        }
        this.flushReady()
      }
      if (unexpectedOwnedRuntimeExit) {
        const cleanup =
          process.platform === 'darwin'
            ? terminateOwnedSession(
                this.paths.python,
                childPid,
                OWNED_PROCESS_GROUP_KILL_WAIT_MS
              )
            : terminateOwnedProcessGroup(
                childPid,
                OWNED_PROCESS_GROUP_KILL_WAIT_MS
              )
        void cleanup
          .then((terminated) => {
            if (terminated) this.clearOwnedRuntime(childPid)
            if (!terminated) {
              this.appendLog(
                `--- sidecar runtime cleanup failed owner=${childPid} ---\n`
              )
            }
          })
          .catch((error: unknown) => {
            if (process.platform === 'darwin') {
              signalSessionSync(this.paths.python, childPid, 'SIGKILL')
            } else {
              signalProcessGroup(childPid, 'SIGKILL')
            }
            this.appendLog(
              `--- sidecar runtime cleanup error owner=${childPid}` +
                ` error=${String(error)} ---\n`
            )
          })
      } else if (!detachChild) {
        this.ownedProcessGroupId = null
        this.ownedSessionId = null
      }
    })
  }

  /** Recovery is requested only after a completed update shutdown. Never start
   * a replacement while an owned process/session is still stopping. */
  async recoverAfterExit(secretsEnv: Record<string, string | undefined>, timeoutMs = 25_000): Promise<void> {
    const deadline = performance.now() + timeoutMs
    const remaining = () => Math.max(1, deadline - performance.now())
    if (this.child) {
      if (this.stopRequestedChildren.has(this.child)) {
        throw new Error('Backend shutdown is still completing; quit Vestry before reopening it')
      }
      await this.waitUntilReady(remaining())
      return
    }
    if (this.ownedSessionId !== null) {
      if (!await waitForSessionToExit(this.paths.python, this.ownedSessionId, remaining())) {
        throw new Error('Previous runtime still owns processes; refusing to start a second backend')
      }
      this.clearOwnedRuntime(this.ownedSessionId)
    }
    if (performance.now() >= deadline) throw new Error('Runtime recovery deadline exceeded')
    // The previous owned runtime has exited. Bind failures are reported by the
    // new child; recovery must never scan/kill a foreign listener on this port.
    this.start(secretsEnv)
    await this.waitUntilReady(remaining())
  }

  /** Application exit: signal the launcher only; it closes services before PostgreSQL.
   * No session-wide SIGTERM/SIGKILL on the normal update path. */
  async stopGracefully(timeoutMs: number): Promise<void> {
    const child = this.child
    const sessionId = this.ownedSessionId
    const deadline = performance.now() + timeoutMs
    if (!child || !this.ownsChild) {
      if (sessionId !== null) {
        if (!await waitForSessionToExit(this.paths.python, sessionId, Math.max(0, deadline - performance.now()))) {
          throw new Error('Owned runtime processes have not exited')
        }
        this.clearOwnedRuntime(sessionId)
      }
      return
    }
    this.stopRequestedChildren.add(child)
    signalOwnedChild(child, false, 'SIGTERM')
    await waitForChildToExit(child, Math.max(0, deadline - performance.now()))
    if (child.exitCode === null && child.signalCode === null) throw new Error('Backend did not finish its graceful shutdown')
    if (sessionId !== null) {
      if (!await waitForSessionToExit(this.paths.python, sessionId, Math.max(0, deadline - performance.now()))) {
        throw new Error('Owned runtime processes have not exited')
      }
      this.clearOwnedRuntime(sessionId)
    }
    // Exit status is diagnostic, not proof of a live runtime. Once the child
    // and its session are gone, neither Quit nor update handoff should restart it.
    if (child.exitCode !== 0) this.appendLog(`--- shutdown completed with code=${child.exitCode} signal=${child.signalCode} ---\n`)
  }

  async stop(timeoutMs = 25_000): Promise<void> {
    const child = this.child
    const processGroupId = this.ownedProcessGroupId
    const sessionId = this.ownedSessionId
    if (
      (!child || !this.ownsChild) &&
      processGroupId === null &&
      sessionId === null
    ) {
      // Attached (not owned) sidecars survive Electron restarts in dev.
      if (!child && this.status.state === 'ready') {
        this.transition({ state: 'stopped', lastError: null, pid: null })
      }
      return
    }
    if (child) this.stopRequestedChildren.add(child)
    if (sessionId !== null) {
      const terminated = await terminateOwnedSession(
        this.paths.python,
        sessionId,
        timeoutMs
      )
      if (terminated) {
        this.clearOwnedRuntime(sessionId)
      } else {
        this.appendLog(
          `--- sidecar session cleanup failed sid=${sessionId} ---\n`
        )
        throw new Error('Owned runtime session could not be terminated')
      }
      return
    }
    if (processGroupId !== null) {
      const terminated = await terminateOwnedProcessGroup(processGroupId, timeoutMs)
      if (terminated) {
        this.clearOwnedRuntime(processGroupId)
      } else {
        this.appendLog(
          `--- sidecar process-group cleanup failed pgid=${processGroupId} ---\n`
        )
        throw new Error('Owned runtime process group could not be terminated')
      }
      return
    }
    if (!child) return
    signalOwnedChild(child, false, 'SIGTERM')
    await waitForChildToExit(child, timeoutMs)
    if (child.exitCode === null && child.signalCode === null) {
      signalOwnedChild(child, false, 'SIGKILL')
      await waitForChildToExit(child, OWNED_PROCESS_GROUP_KILL_WAIT_MS)
    }
  }

  isRestarting(): boolean { return this.restartPromise !== null }

  restart(secretsEnv: Record<string, string | undefined>, backendRoot?: string): Promise<void> {
    if (this.restartPromise) {
      if (backendRoot) return Promise.reject(new Error('Backend restart already in progress'))
      return this.restartPromise
    }
    this.restartPromise = (async () => {
      await this.stopOwnedOrKillPort()
      this.transition({
        state: 'stopped',
        apiPort: null,
        pgPort: null,
        pid: null,
        lastError: null,
      })
      if (backendRoot) this.paths.backendRoot = backendRoot
      this.start(secretsEnv)
      await this.waitUntilReady()
    })().finally(() => {
      this.restartPromise = null
    })
    return this.restartPromise
  }

  async exportEncryptedBackup(
    destination: string,
    passphrase: string,
    appVersion: string,
    onProgress?: (stage: DesktopBackupStage) => void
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
      passphrase,
      onProgress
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
    secretsEnv: Record<string, string | undefined>,
    onProgress?: (stage: DesktopBackupStage) => void
  ): Promise<void> {
    onProgress?.('verifying')
    await this.verifyEncryptedBackup(source, passphrase, appVersion)
    if (!this.child || !this.ownsChild) {
      throw new Error('Restore is only available while Vestry owns its local database')
    }

    onProgress?.('stopping')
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
        passphrase,
        onProgress
      )
    } catch (error) {
      restoreError = error
    }

    onProgress?.('restarting')
    this.start(secretsEnv)
    await this.waitUntilReady()
    if (restoreError) throw restoreError
  }

  private runBackupHelper(
    command: 'export' | 'verify' | 'restore',
    args: string[],
    passphrase: string,
    onProgress?: (stage: DesktopBackupStage) => void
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
      // readline handles JSON lines split across stdout chunks.
      const lines = child.stdout ? readline.createInterface({ input: child.stdout }) : null
      lines?.on('line', (line) => {
        try {
          const event = JSON.parse(line)
          if (event?.event === 'backup-progress' && DESKTOP_BACKUP_STAGES.includes(event.stage)) {
            onProgress?.(event.stage)
          }
        } catch {
          // Ordinary helper output is not a progress event.
        }
      })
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
        lines?.close()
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
    if (
      (this.child && this.ownsChild) ||
      this.ownedProcessGroupId !== null ||
      this.ownedSessionId !== null
    ) {
      await this.stop()
      return
    }
    const port = this.status.apiPort ?? this.preferredApiPort()
    if (this.socketPath) {
      const pids = await findManagedSidecarPids(port, this.dataHome)
      for (const pid of pids) await terminateOwnedSession(this.paths.python, pid, 10_000)
      return
    }
    // An exited backend has no listener to identify or stop. Still refuse to
    // terminate another application's process if the port has been reused.
    if (!(await isPortListening(port))) return
    const probe = await probeSidecar(`http://127.0.0.1:${port}/health`)
    if (!probe.isVestry || probe.protocol !== DESKTOP_SIDECAR_PROTOCOL) {
      throw new Error(`Refusing to stop an unidentified process on port ${port}`)
    }
    await killListenersOnPort(port)
    this.child = null
    this.ownsChild = false
  }

  private clearOwnedRuntime(ownerId: number): void {
    if (this.ownedProcessGroupId === ownerId) this.ownedProcessGroupId = null
    if (this.ownedSessionId === ownerId) this.ownedSessionId = null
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

async function probeSidecar(healthUrl: string, socketPath?: string): Promise<SidecarHealthProbe> {
  try {
    const response = socketPath ? await new Promise<Response>((resolve, reject) => {
      const request = http.get({ socketPath, path: new URL(healthUrl).pathname, signal: AbortSignal.timeout(1500) }, incoming => {
        const chunks: Buffer[] = []
        incoming.on('data', chunk => chunks.push(chunk))
        incoming.on('error', reject)
        incoming.on('end', () => resolve(new Response(Buffer.concat(chunks), { status: incoming.statusCode })))
      })
      request.on('error', reject)
    }) : await fetch(healthUrl, { signal: AbortSignal.timeout(1500) })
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
    }
  } catch {
    return {
      reachable: false,
      isVestry: false,
      ready: false,
      protocol: null,
      buildId: null,
    }
  }
}

function isCompatibleSidecar(
  probe: SidecarHealthProbe,
  expectedBuildId: string | null
): boolean {
  return (
    probe.reachable &&
    probe.isVestry &&
    probe.ready &&
    probe.protocol === DESKTOP_SIDECAR_PROTOCOL &&
    (!expectedBuildId || probe.buildId === expectedBuildId)
  )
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

async function terminateOwnedSession(
  python: string,
  sessionId: number,
  timeoutMs: number
): Promise<boolean> {
  await signalSession(python, sessionId, 'SIGTERM')
  if (await waitForSessionToExit(python, sessionId, timeoutMs)) return true
  await signalSession(python, sessionId, 'SIGKILL')
  return waitForSessionToExit(
    python,
    sessionId,
    OWNED_PROCESS_GROUP_KILL_WAIT_MS
  )
}

async function signalSession(
  python: string,
  sessionId: number,
  signal: NodeJS.Signals
): Promise<void> {
  const processGroupIds = await readSessionProcessGroups(python, sessionId)
  for (const processGroupId of processGroupIds) {
    signalProcessGroup(processGroupId, signal)
  }
}

function signalSessionSync(
  python: string,
  sessionId: number,
  signal: NodeJS.Signals
): void {
  let processGroupIds: number[] = []
  try {
    const probe = spawnSync(
      python,
      ['-I', '-B', '-c', MACOS_SESSION_PROCESS_GROUP_QUERY, String(sessionId)],
      {
        encoding: 'utf8',
        maxBuffer: 4 * 1024 * 1024,
        timeout: MACOS_SESSION_QUERY_TIMEOUT_MS,
      }
    )
    if (!probe.error && probe.status === 0) {
      processGroupIds = parseSessionProcessGroupIds(probe.stdout, sessionId)
    }
  } catch {
    // The direct backend group signal below remains a final fallback.
  }
  if (processGroupIds.length === 0) {
    signalProcessGroup(sessionId, signal)
    return
  }
  for (const processGroupId of processGroupIds) {
    signalProcessGroup(processGroupId, signal)
  }
}

async function waitForSessionToExit(
  python: string,
  sessionId: number,
  timeoutMs: number
): Promise<boolean> {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if ((await readSessionProcessGroups(python, sessionId)).length === 0) return true
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  return (await readSessionProcessGroups(python, sessionId)).length === 0
}

function readSessionProcessGroups(
  python: string,
  sessionId: number
): Promise<number[]> {
  if (process.platform !== 'darwin' || sessionId <= 0) {
    return Promise.resolve([])
  }
  return new Promise((resolve, reject) => {
    const probe = spawn(
      python,
      ['-I', '-B', '-c', MACOS_SESSION_PROCESS_GROUP_QUERY, String(sessionId)],
      { stdio: ['ignore', 'pipe', 'pipe'] }
    )
    let stdout = ''
    let stderr = ''
    let settled = false
    let timeout: NodeJS.Timeout | null = null
    const settle = (completion: () => void) => {
      if (settled) return
      settled = true
      if (timeout) clearTimeout(timeout)
      completion()
    }
    probe.stdout?.on('data', (chunk: Buffer) => {
      stdout += chunk.toString('utf8')
    })
    probe.stderr?.on('data', (chunk: Buffer) => {
      stderr += chunk.toString('utf8')
    })
    probe.once('error', (error) => settle(() => reject(error)))
    probe.once('close', (code) => {
      settle(() => {
        if (code === 0) {
          resolve(parseSessionProcessGroupIds(stdout, sessionId))
          return
        }
        reject(
          new Error(
            `Could not enumerate backend session ${sessionId}: ${stderr.trim()}`
          )
        )
      })
    })
    timeout = setTimeout(() => {
      probe.kill('SIGKILL')
      settle(() =>
        reject(new Error(`Timed out enumerating backend session ${sessionId}`))
      )
    }, MACOS_SESSION_QUERY_TIMEOUT_MS)
  })
}

function parseSessionProcessGroupIds(stdout: string, sessionId: number): number[] {
  const processGroupIds = new Set<number>()
  for (const line of stdout.split('\n')) {
    const processGroupId = Number(line.trim())
    if (processGroupId > 0) processGroupIds.add(processGroupId)
  }
  return [...processGroupIds].sort((left, right) => {
    if (left === sessionId) return 1
    if (right === sessionId) return -1
    return left - right
  })
}

function signalProcessGroup(
  processGroupId: number,
  signal: NodeJS.Signals
): void {
  if (process.platform === 'win32' || processGroupId <= 0) return
  try {
    process.kill(-processGroupId, signal)
  } catch {
    // Already gone.
  }
}

async function terminateOwnedProcessGroup(
  processGroupId: number,
  timeoutMs: number
): Promise<boolean> {
  signalProcessGroup(processGroupId, 'SIGTERM')
  if (await waitForProcessGroupToExit(processGroupId, timeoutMs)) return true
  signalProcessGroup(processGroupId, 'SIGKILL')
  return waitForProcessGroupToExit(
    processGroupId,
    OWNED_PROCESS_GROUP_KILL_WAIT_MS
  )
}

async function waitForProcessGroupToExit(
  processGroupId: number,
  timeoutMs: number
): Promise<boolean> {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (!processGroupExists(processGroupId)) return true
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  return !processGroupExists(processGroupId)
}

function processGroupExists(processGroupId: number): boolean {
  if (process.platform === 'win32' || processGroupId <= 0) return false
  try {
    process.kill(-processGroupId, 0)
    return true
  } catch {
    return false
  }
}

function waitForChildToExit(
  child: ChildProcess,
  timeoutMs: number
): Promise<boolean> {
  if (child.exitCode !== null || child.signalCode !== null) {
    return Promise.resolve(true)
  }
  return new Promise((resolve) => {
    const finish = (exited: boolean) => {
      clearTimeout(timer)
      child.off('exit', onExit)
      resolve(exited)
    }
    const onExit = () => finish(true)
    const timer = setTimeout(() => finish(false), timeoutMs)
    child.once('exit', onExit)
    if (child.exitCode !== null || child.signalCode !== null) finish(true)
  })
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
