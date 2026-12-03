import * as fs from 'node:fs'
import * as path from 'node:path'

export interface WorkspaceState {
  bounds?: { x: number; y: number; width: number; height: number }
  maximized?: boolean
  route?: string
  backgroundColor?: string
}

/** Restore locations, not one-shot commands or authentication callbacks. */
export function restorableRoute(value: string): string | undefined {
  const url = new URL(value, 'http://workspace.local')
  if (!/^\/(chat|overview|accounts|transactions|budgeting|budget|goals|categories|installments|subscriptions|settings|skills|memory|research|automations|notifications)(\/|$)/.test(url.pathname)) return
  const params = new URLSearchParams()
  for (const key of ['session', 'tab']) {
    const value = url.searchParams.get(key)
    if (value) params.set(key, value)
  }
  return url.pathname + (params.size ? `?${params}` : '')
}

export function readWorkspaceState(file: string): WorkspaceState {
  try {
    const data = JSON.parse(fs.readFileSync(file, 'utf8'))
    const bounds = data.bounds
    return {
      bounds: bounds && ['x', 'y', 'width', 'height'].every(k => Number.isFinite(bounds[k])) &&
        bounds.width >= 1024 && bounds.height >= 640 ? bounds : undefined,
      maximized: data.maximized === true,
      route: typeof data.route === 'string' ? restorableRoute(data.route) : undefined,
      backgroundColor: typeof data.backgroundColor === 'string' && /^#[\da-f]{6}$/i.test(data.backgroundColor)
        ? data.backgroundColor : undefined,
    }
  } catch { return {} }
}

export function writeWorkspaceState(file: string, state: WorkspaceState): void {
  fs.mkdirSync(path.dirname(file), { recursive: true })
  const temporary = `${file}.${process.pid}.tmp`
  fs.writeFileSync(temporary, JSON.stringify(state), { mode: 0o600 })
  fs.renameSync(temporary, file)
}

export function visibleBounds(bounds: WorkspaceState['bounds'], displays: Array<{ workArea: { x: number; y: number; width: number; height: number } }>): WorkspaceState['bounds'] {
  if (!bounds) return
  // A disconnected monitor must not strand the window off-screen.
  const display = displays.find(({ workArea: a }) =>
    bounds.x + 80 <= a.x + a.width && bounds.x + bounds.width - 80 >= a.x &&
    bounds.y >= a.y && bounds.y + 40 <= a.y + a.height)
  if (!display) return
  return { ...bounds, width: Math.min(bounds.width, display.workArea.width), height: Math.min(bounds.height, display.workArea.height) }
}
