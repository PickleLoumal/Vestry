import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process'
import { createInterface } from 'node:readline'
import type { DesktopUpdateState } from './update-status'

export type UpdateUIAction =
  | { action: 'download' | 'install' | 'cancel' | 'later' | 'skip' | 'check' }
  | { action: 'autoDownload'; value: boolean }

export interface UpdateUIModel {
  state: DesktopUpdateState
  currentVersion: string
  releaseNotes: string
  autoDownload: boolean
  message?: string
}

export interface NativeUpdateUI {
  render(model: UpdateUIModel, show?: 'foreground' | 'background'): void
  hide(): void
  dispose(): void
}

export function parseUpdateUIAction(line: string): UpdateUIAction | null {
  try {
    const value = JSON.parse(line)
    if (value?.action === 'autoDownload' && typeof value.value === 'boolean') {
      return { action: 'autoDownload', value: value.value }
    }
    if (['download', 'install', 'cancel', 'later', 'skip', 'check'].includes(value?.action)) {
      return { action: value.action }
    }
  } catch { /* Only JSON action messages belong to this protocol. */ }
  return null
}

/** Presentation only: the helper never downloads, installs, or accesses ledger data. */
export function createNativeUpdateUI(
  executable: string, hostApp: string,
  onAction: (action: UpdateUIAction) => void, onError: (error: unknown) => void,
): NativeUpdateUI {
  let child: ChildProcessWithoutNullStreams | undefined
  let disposed = false
  const start = () => {
    if (child || disposed) return
    const process = spawn(executable, [hostApp], { stdio: ['pipe', 'pipe', 'pipe'] })
    child = process
    let reported = false
    const report = (error: unknown) => {
      if (disposed || reported) return
      reported = true
      onError(error)
    }
    const lines = createInterface({ input: process.stdout })
    lines.on('line', line => {
      const action = parseUpdateUIAction(line)
      if (action && !disposed) onAction(action)
    })
    process.stderr.on('data', () => { /* AppKit diagnostics are not protocol messages. */ })
    process.stdin.on('error', report)
    process.on('error', report)
    process.on('close', (code, signal) => {
      lines.close()
      if (child === process) child = undefined
      report(new Error(`Native update window exited (${code ?? signal})`))
    })
  }
  return {
    render(model, show) {
      if (disposed) return
      if (show) start()
      child?.stdin.write(`${JSON.stringify({ command: 'render', ...model, show })}\n`)
    },
    hide() { child?.stdin.write('{"command":"hide"}\n') },
    dispose() {
      disposed = true
      child?.stdin.end()
      child?.kill()
      child = undefined
    },
  }
}
