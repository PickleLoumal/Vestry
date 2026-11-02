import { app } from 'electron'
import { spawn, type ChildProcess } from 'node:child_process'
import * as path from 'node:path'
import { createInterface } from 'node:readline'

/** TCC must receive the running application's real bundle, including Electron in dev. */
export function messagesAccessApplication(executable: string): string {
  const resolved = path.resolve(executable)
  const marker = `.app${path.sep}Contents${path.sep}`
  const index = resolved.lastIndexOf(marker)
  if (index < 0) throw new Error('The running desktop application bundle could not be found.')
  return resolved.slice(0, index + 4)
}

/** AppKit owns the accessory window, system-window placement and native file drag. */
export class MessagesAccessGuide {
  private process: ChildProcess | null = null

  constructor(
    private readonly executable: string,
    private readonly onGranted: () => void,
    private readonly onClosed: () => void,
    private readonly onError: (error: Error) => void,
  ) {}

  async open(): Promise<void> {
    this.close()
    const child = spawn(this.executable, [
      messagesAccessApplication(app.getPath('exe')), 'Vestry'],
    { stdio: ['ignore', 'pipe', 'pipe'] })
    this.process = child
    let stderr = ''
    let ready = false
    let outcome = ''
    child.stderr.on('data', chunk => { stderr += chunk })
    const lines = createInterface({ input: child.stdout })
    await new Promise<void>((resolve, reject) => {
      child.once('error', reject)
      lines.on('line', line => {
        if (line === 'ready') { ready = true; resolve() }
        else outcome = line
      })
      child.once('close', (code, signal) => {
        lines.close()
        if (this.process !== child) { resolve(); return }
        this.process = null
        if (code !== 0 || signal || outcome === 'failed' || !ready) {
          const error = new Error(stderr.trim() || 'Messages permission setup could not open.')
          if (ready) this.onError(error)
          else reject(error)
        } else {
          if (outcome === 'granted') this.onGranted()
          this.onClosed()
        }
      })
    })
  }

  close(): void {
    this.process?.kill()
    this.process = null
  }

  dispose(): void { this.close() }
}
