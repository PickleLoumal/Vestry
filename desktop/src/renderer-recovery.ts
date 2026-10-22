import type { WebContents } from 'electron'

/** Recover only the renderer. The resident sidecar/run must never be restarted
 * or resubmitted here. Successful page loads do not reset the crash-loop budget.
 */
export function installRendererRecovery(
  contents: WebContents,
  options: {
    canReload: () => boolean
    report: (details: Electron.RenderProcessGoneDetails) => void
    now?: () => number
    bootstrap?: {
      isAppUrl: (url: string) => boolean
      hostReady?: () => Promise<unknown>
      unavailable: () => void
      ready: (successful: boolean) => void
    }
  }
) {
  const now = options.now ?? Date.now
  let attempts: number[] = []
  let timer: ReturnType<typeof setTimeout> | undefined
  let disposed = false
  let bootstrapTimer: ReturnType<typeof setTimeout> | undefined
  let bootstrapped = false
  let navigation = 0
  const unavailable = () => {
    navigation += 1
    if (bootstrapTimer) clearTimeout(bootstrapTimer)
    bootstrapTimer = undefined
    if (!disposed && !contents.isDestroyed()) options.bootstrap?.unavailable()
  }
  const onNavigation = (_event: unknown, url: string, inPlace: boolean, mainFrame: boolean) => {
    if (!mainFrame || inPlace || !options.bootstrap?.isAppUrl(url)) return
    bootstrapped = false
    if (bootstrapTimer) clearTimeout(bootstrapTimer)
    bootstrapTimer = undefined
    const generation = ++navigation
    const startDeadline = () => {
      if (generation === navigation && !disposed && !bootstrapped && !contents.isDestroyed()) {
        bootstrapTimer = setTimeout(unavailable, 30_000)
      }
    }
    // Slow migrations are host work, not a blank renderer. Boot owns host
    // failures; start the original renderer deadline only after admission.
    if (options.bootstrap.hostReady) void options.bootstrap.hostReady().then(startDeadline, () => {})
    else startDeadline()
  }
  const onFailedLoad = (_event: unknown, code: number, _description: string, url: string, mainFrame: boolean) => {
    if (mainFrame && code !== -3 && options.bootstrap?.isAppUrl(url)) unavailable()
  }
  const bootstrapComplete = (successful = true) => {
    if (disposed || bootstrapped) return
    bootstrapped = true
    if (bootstrapTimer) clearTimeout(bootstrapTimer)
    bootstrapTimer = undefined
    options.bootstrap?.ready(successful)
  }
  const onGone = (_event: Electron.Event, details: Electron.RenderProcessGoneDetails) => {
    try { options.report(details) } catch { /* Diagnostics cannot block recovery. */ }
    if (disposed || timer || contents.isDestroyed() || !options.canReload()) return
    if (!['oom', 'crashed', 'abnormal-exit'].includes(details.reason)) return
    attempts = attempts.filter((at) => now() - at < 60_000)
    if (attempts.length >= 2) { unavailable(); return }
    const delay = attempts.length === 0 ? 500 : 1500
    attempts.push(now())
    timer = setTimeout(() => {
      timer = undefined
      if (disposed || contents.isDestroyed() || !options.canReload()) return
      try { contents.reload() } catch { /* Keep the bounded budget on reload failure. */ }
    }, delay)
  }
  const dispose = () => {
    disposed = true
    if (timer) clearTimeout(timer)
    if (bootstrapTimer) clearTimeout(bootstrapTimer)
    contents.removeListener('did-start-navigation', onNavigation)
    contents.removeListener('did-fail-load', onFailedLoad)
    timer = undefined
    contents.removeListener('render-process-gone', onGone)
    contents.removeListener('destroyed', dispose)
  }
  contents.on('did-start-navigation', onNavigation)
  contents.on('did-fail-load', onFailedLoad)
  contents.on('render-process-gone', onGone)
  contents.once('destroyed', dispose)
  return Object.assign(dispose, { bootstrapComplete })
}
