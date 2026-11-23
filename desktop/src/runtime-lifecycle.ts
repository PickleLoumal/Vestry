export type RuntimePhase = 'running' | 'stopping' | 'stopped' | 'failed'
export interface RuntimeLifecycleDriver {
  check: () => void
  stop: (remainingMs: number) => Promise<void>
  forceStop: () => Promise<void>
}

export class RuntimeLifecycle {
  private pending: Promise<void> | null = null
  private currentPhase: RuntimePhase = 'running'
  constructor(private readonly driver: RuntimeLifecycleDriver, private readonly budgetMs = 25_000) {}

  get phase(): RuntimePhase { return this.currentPhase }
  get blocksWork(): boolean { return this.phase !== 'running' || this.pending !== null }

  shutdown(): Promise<void> {
    if (this.pending) return this.pending
    if (this.phase === 'stopped') return Promise.resolve()
    this.pending = (async () => {
      this.driver.check()
      this.currentPhase = 'stopping'
      try {
        await this.driver.stop(this.budgetMs)
        this.currentPhase = 'stopped'
      } catch (error) {
        this.currentPhase = 'failed'
        throw error
      }
    })().finally(() => { this.pending = null })
    return this.pending
  }

  async forceStop(): Promise<void> {
    // Only offered after the normal shutdown attempt has settled.
    if (this.pending) throw new Error('Runtime operation is still completing')
    // A restore helper owns database replacement outside the sidecar process.
    // Recheck at the action boundary, even if the dialog opened before it began.
    this.driver.check()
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
    if (lifecycle.phase === 'stopped') return
    event.preventDefault()
    if (request) return
    request = lifecycle.shutdown().then(() => app.quit()).catch(onFailure)
      .catch(error => console.error('[vestry] quit error reporting failed', error))
      .finally(() => { request = null })
  }
  app.on('before-quit', listener)
  return () => app.removeListener('before-quit', listener)
}
