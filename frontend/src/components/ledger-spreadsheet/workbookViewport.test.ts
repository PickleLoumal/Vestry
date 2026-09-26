import { Engine, type IRender, type Canvas } from '@univerjs/engine-render'
import { bindWorkbookViewport } from './workbookViewport'
import { Subject } from 'rxjs'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

let observers: Set<{ callback: ResizeObserverCallback; targets: Set<Element> }>
let idle: Map<number, IdleRequestCallback>
let intersections: number
beforeEach(() => {
  observers = new Set()
  idle = new Map()
  intersections = 0
  vi.stubGlobal(
    'ResizeObserver',
    class {
      targets = new Set<Element>()
      constructor(public callback: ResizeObserverCallback) {
        observers.add(this)
      }
      observe(target: Element) {
        this.targets.add(target)
      }
      unobserve(target: Element) {
        this.targets.delete(target)
      }
      disconnect() {
        this.targets.clear()
        observers.delete(this)
      }
    }
  )
  vi.stubGlobal(
    'IntersectionObserver',
    class {
      constructor() {
        intersections++
      }
      observe() {}
      disconnect() {}
    }
  )
  vi.stubGlobal('requestIdleCallback', (callback: IdleRequestCallback) => {
    const id = idle.size + 1
    idle.set(id, callback)
    return id
  })
  vi.stubGlobal('cancelIdleCallback', (id: number) => idle.delete(id))
})
afterEach(() => {
  document.body.replaceChildren()
  vi.unstubAllGlobals()
})

// Exercise the installed engine's actual mount/observer scheduling; only canvas
// painting is replaced, so this can run under the user's code-only constraint.
function engineFixture() {
  const host = document.createElement('div')
  const canvas = document.createElement('canvas')
  let width = 640
  host.getBoundingClientRect = () => new DOMRect(100, 100, width, 600)
  document.body.append(host)
  const engine = Object.create(Engine.prototype) as Engine
  const begin = new Subject<number>()
  const painted = new Subject<Canvas | null>()
  const resize = vi.fn(() => {
    canvas.style.width = `${width}px`
    canvas.style.height = '600px'
  })
  Object.assign(engine, { getCanvasElement: () => canvas, resize, beginFrame$: begin })
  engine.mount(host)
  const render = {
    engine,
    scene: { afterRender$: painted, makeDirty: vi.fn() },
  } as unknown as IRender
  return {
    host,
    canvas,
    engine,
    render,
    resize,
    begin,
    painted,
    setWidth(next: number) {
      width = next
      for (const observer of observers)
        if (observer.targets.has(host)) observer.callback([], {} as ResizeObserver)
    },
  }
}

it('reproduces a blank canvas strip during continuous resize without idle time', () => {
  const f = engineFixture()
  try {
    for (const width of [720, 800, 960]) {
      f.setWidth(width)
      f.begin.next(width)
      f.painted.next(null)
      expect(f.canvas.style.width).toBe('640px')
    }
    expect(idle.size).toBe(1)
    expect(f.resize).toHaveBeenCalledTimes(1)
  } finally {
    f.engine.unmount()
  }
})

it('reproduces independent layout observers for each cell popup subscription', () => {
  const f = engineFixture()
  const subscriptions = Array.from({ length: 40 }, () => f.engine.clientRect$.subscribe())
  try {
    expect(intersections).toBe(40)
  } finally {
    for (const sub of subscriptions) sub.unsubscribe()
    f.engine.unmount()
  }
})

it('resizes before each render frame without idle work and updates the layer only after paint', () => {
  const f = engineFixture()
  const frames: string[] = []
  const binding = bindWorkbookViewport(f.render, (layer) => {
    frames.push(layer.style.width)
    expect(layer.parentElement).toBe(f.host)
  })!
  try {
    expect([...observers].filter((observer) => observer.targets.has(f.host))).toHaveLength(1)
    for (const width of [720, 800, 960]) {
      f.setWidth(width)
      f.setWidth(width + 10)
      f.begin.next(width)
      expect(f.canvas.style.width).toBe(`${width + 10}px`)
      f.painted.next({} as Canvas)
      expect(frames.at(-1)).toBe(`${width + 10}px`)
    }
    expect(f.resize).toHaveBeenCalledTimes(4)
    expect(idle.size).toBe(0)
    expect(intersections).toBe(0)
    binding.invalidate()
    expect(f.render.scene.makeDirty).toHaveBeenCalledOnce()
  } finally {
    binding.dispose()
    f.engine.unmount()
  }
  expect(f.host.querySelector('.vestry-workbook-cell-layer')).toBeNull()
  expect([...observers].some((observer) => observer.targets.has(f.host))).toBe(false)
})
