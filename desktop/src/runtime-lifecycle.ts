/** One owner for normal quit and update handoff. Preparation never kills busy work. */
export interface RuntimeLifecycleDriver {
  prepare: (remainingMs: number) => Promise<boolean>
  stop: (remainingMs: number) => Promise<void>
  recover: () => Promise<void>
  changed: (stopping: boolean) => void
}

export class RuntimeLifecycle {
  private pending: Promise<void> | null = null
  private recovery: Promise<void> | null = null
  private stopped = false
  private needsRecovery = false
  constructor(private readonly driver: RuntimeLifecycleDriver, private readonly budgetMs = 25_000) {}

  prepare(): Promise<void> {
    if (this.pending) return this.pending
    if (this.stopped) return Promise.resolve()
    if (this.recovery) return Promise.reject(new Error('Runtime recovery is still in progress'))
    this.needsRecovery = true
    this.driver.changed(true)
    const deadline = performance.now() + this.budgetMs
    const remaining = () => Math.max(0, deadline - performance.now())
    this.pending = (async () => {
      try {
        while (!await this.driver.prepare(remaining())) {
          if (remaining() < 1000) throw new Error('Active work has not finished. Try quitting again when it completes.')
          await new Promise(resolve => setTimeout(resolve, Math.min(250, remaining())))
        }
        if (remaining() < 1000) throw new Error('Runtime shutdown deadline exceeded')
        await this.driver.stop(remaining())
        this.stopped = true
      } catch (error) {
        await this.recover()
        throw error
      }
    })().finally(() => { this.pending = null })
    return this.pending
  }

  recover(): Promise<void> {
    if (this.recovery) return this.recovery
    if (!this.needsRecovery) return Promise.resolve()
    this.recovery = this.driver.recover().then(() => {
      this.stopped = false
      this.needsRecovery = false
      this.driver.changed(false)
    }).finally(() => { this.recovery = null })
    return this.recovery
  }
}
