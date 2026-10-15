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
  }
): () => void {
  const now = options.now ?? Date.now
  let attempts: number[] = []
  let timer: ReturnType<typeof setTimeout> | undefined
  let disposed = false
  const onGone = (_event: Electron.Event, details: Electron.RenderProcessGoneDetails) => {
    try { options.report(details) } catch { /* Diagnostics cannot block recovery. */ }
    if (disposed || timer || contents.isDestroyed() || !options.canReload()) return
    if (!['oom', 'crashed', 'abnormal-exit'].includes(details.reason)) return
    attempts = attempts.filter((at) => now() - at < 60_000)
    if (attempts.length >= 2) return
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
    timer = undefined
    contents.removeListener('render-process-gone', onGone)
    contents.removeListener('destroyed', dispose)
  }
  contents.on('render-process-gone', onGone)
  contents.once('destroyed', dispose)
  return dispose
}
