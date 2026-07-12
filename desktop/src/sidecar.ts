import { type ChildProcess, spawn } from 'node:child_process'
import * as fs from 'node:fs'
import * as path from 'node:path'
import * as readline from 'node:readline'
import type { RuntimePaths } from './paths'

/**
 * Lifecycle of the single Python sidecar (embedded PG + FastAPI + SPA).
 *
 * The sidecar prints a line protocol on stdout:
 *   VESTRY_DESKTOP_PG_READY port=5842 reused=false
 *   VESTRY_DESKTOP_READY port=8642
 *   VESTRY_DESKTOP_FATAL stage=... error=...
 */

export const DEFAULT_API_PORT = 8642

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

export class SidecarManager {
  private child: ChildProcess | null = null
  private status: SidecarStatus = {
    state: 'stopped',
    apiPort: null,
    pgPort: null,
    pid: null,
    lastError: null,
  }
  private readyResolvers: Array<(status: SidecarStatus) => void> = []

  constructor(
    private readonly paths: RuntimePaths,
    private readonly dataHome: string,
    private readonly events: SidecarEvents,
    private readonly logFile: string
  ) {}

  getStatus(): SidecarStatus {
    return { ...this.status }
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

  start(secretsEnv: Record<string, string | undefined>): void {
    if (this.child) return
    this.transition({ state: 'starting', lastError: null })

    const preferredApiPort = parsePreferredPort(
      process.env.VESTRY_DESKTOP_API_PORT,
      DEFAULT_API_PORT
    )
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
      ...process.env,
      ...secretsEnv,
      PYTHONPATH: this.paths.backendRoot,
      PYTHONUNBUFFERED: '1',
      VESTRY_AUTOMATION_ROOT: path.join(this.dataHome, 'automations'),
    }
    if (this.paths.pgBinDir && fs.existsSync(this.paths.pgBinDir)) {
      env.VESTRY_PG_BIN = this.paths.pgBinDir
    }

    fs.mkdirSync(path.dirname(this.logFile), { recursive: true })
    const logStream = fs.createWriteStream(this.logFile, { flags: 'a' })
    logStream.write(`\n--- sidecar start ${new Date().toISOString()} ---\n`)

    const child = spawn(this.paths.python, args, {
      cwd: this.paths.backendRoot,
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    this.child = child
    this.transition({ pid: child.pid ?? null })

    const stdout = readline.createInterface({ input: child.stdout! })
    stdout.on('line', (line) => {
      logStream.write(`${line}\n`)
      this.events.onLog(line)
      this.handleProtocolLine(line)
    })
    child.stderr!.on('data', (chunk: Buffer) => {
      logStream.write(chunk)
    })

    child.on('error', (error) => {
      this.transition({ state: 'failed', lastError: error.message })
      this.flushReady()
    })
    child.on('exit', (code, signal) => {
      logStream.write(`--- sidecar exit code=${code} signal=${signal} ---\n`)
      logStream.end()
      this.child = null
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

  private stopRequested = false

  async stop(timeoutMs = 25_000): Promise<void> {
    const child = this.child
    if (!child) return
    this.stopRequested = true
    child.kill('SIGTERM')
    await new Promise<void>((resolve) => {
      const timer = setTimeout(() => {
        child.kill('SIGKILL')
        resolve()
      }, timeoutMs)
      child.once('exit', () => {
        clearTimeout(timer)
        resolve()
      })
    })
  }

  async restart(secretsEnv: Record<string, string | undefined>): Promise<void> {
    await this.stop()
    this.start(secretsEnv)
  }

  private handleProtocolLine(line: string): void {
    if (line.startsWith('VESTRY_DESKTOP_PG_READY')) {
      this.transition({ pgPort: parseField(line, 'port') })
      return
    }
    if (line.startsWith('VESTRY_DESKTOP_READY')) {
      this.transition({ state: 'ready', apiPort: parseField(line, 'port') })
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
