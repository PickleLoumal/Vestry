/** Own shutdown once. After services start stopping, only an explicit update
 * recovery may start them again; ordinary Quit always moves toward termination. */
export type RuntimePhase = 'running' | 'preparing' | 'stopping' | 'stopped' | 'recovering' | 'failed'
export interface RuntimeLifecycleDriver {
  check: () => void
  prepare: (remainingMs: number) => Promise<void>
  stop: (remainingMs: number) => Promise<void>
  recover: (remainingMs: number) => Promise<void>
  forceStop: () => Promise<void>
  warning: (error: unknown) => void
}

export class RuntimeLifecycle {
  private pending: Promise<void> | null = null
  private recovery: Promise<void> | null = null
  private currentPhase: RuntimePhase = 'running'
  private intent: 'quit' | 'update' | null = null
  constructor(private readonly driver: RuntimeLifecycleDriver, private readonly budgetMs = 25_000) {}

  get phase(): RuntimePhase { return this.currentPhase }
  get blocksWork(): boolean { return this.phase !== 'running' || this.pending !== null }

  shutdown(reason: 'quit' | 'update'): Promise<void> {
    // A user's Quit supersedes an update's desire to restore the application.
    if (reason === 'quit' || this.intent === null) this.intent = reason
    if (this.pending) return this.pending
    if (this.phase === 'stopped') return Promise.resolve()
    const recovering = this.recovery
    this.pending = (async () => {
      if (recovering) await recovering.catch(() => {})
      // Data replacement/backup may veto BEFORE any shutdown side effect.
      try { this.driver.check() }
      catch (error) {
        if (this.phase === 'running') this.intent = null
        throw error
      }
      this.currentPhase = 'preparing'
      const deadline = performance.now() + this.budgetMs
      const remaining = () => Math.max(1, Math.floor(deadline - performance.now()))
      try {
        try { await this.driver.prepare(remaining()) }
        catch (error) {
          try { this.driver.warning(error) } catch { /* Reporting must not veto shutdown. */ }
        }
        // An unavailable HTTP server cannot veto termination of our own child.
        this.currentPhase = 'stopping'
        await this.driver.stop(remaining())
        this.currentPhase = 'stopped'
      } catch (error) {
        this.currentPhase = 'failed'
        throw error
      }
    })().finally(() => { this.pending = null })
    return this.pending
  }

  recover(): Promise<void> {
    if (this.intent === 'quit') return Promise.resolve()
    if (this.recovery) return this.recovery
    if (this.phase === 'running') return Promise.resolve()
    if (this.phase !== 'stopped') return Promise.reject(new Error('Runtime has not stopped; quit or retry shutdown before recovering'))
    this.currentPhase = 'recovering'
    this.recovery = Promise.resolve().then(() => this.driver.recover(this.budgetMs)).then(() => {
      this.currentPhase = 'running'
      if (this.intent !== 'quit') this.intent = null
    }).catch(error => {
      this.currentPhase = 'failed'
      throw error
    }).finally(() => { this.recovery = null })
    return this.recovery
  }

  async forceStop(): Promise<void> {
    // Only offered after the normal shutdown attempt has settled.
    if (this.pending || this.recovery) throw new Error('Runtime operation is still completing')
    // A restore helper owns database replacement outside the sidecar process.
    // Recheck at the action boundary, even if the dialog opened before it began.
    this.driver.check()
    this.intent = 'quit'
    this.currentPhase = 'stopping'
    try {
      await this.driver.forceStop()
      this.currentPhase = 'stopped'
    } catch (error) {
      this.currentPhase = 'failed'
      throw error
    }
  }
}

interface QuitEvent { preventDefault(): void }
interface QuitApp {
  on(event: 'before-quit', listener: (event: QuitEvent) => void): unknown
  removeListener(event: 'before-quit', listener: (event: QuitEvent) => void): unknown
  quit(): void
}

/** The same event boundary used by Cmd-Q, the application menu and the Dock.
 * Coalesce both shutdown AND its error dialog, and release the request on failure. */
export function bindQuitLifecycle(app: QuitApp, lifecycle: RuntimeLifecycle,
  onFailure: (error: unknown) => Promise<void>): () => void {
  let request: Promise<void> | null = null
  const listener = (event: QuitEvent) => {
    if (lifecycle.phase === 'stopped') { void lifecycle.shutdown('quit'); return }
    event.preventDefault()
    if (request) return
    request = lifecycle.shutdown('quit').then(() => app.quit()).catch(onFailure)
      .catch(error => console.error('[vestry] quit error reporting failed', error))
      .finally(() => { request = null })
  }
  app.on('before-quit', listener)
  return () => app.removeListener('before-quit', listener)
}
