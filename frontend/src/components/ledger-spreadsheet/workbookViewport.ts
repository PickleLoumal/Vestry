import type { IRender } from '@univerjs/engine-render'

/** One resize owner and one post-paint pass for the whole workbook. */
export function bindWorkbookViewport(render: IRender, onPaint: (layer: HTMLDivElement) => void) {
  const { engine, scene } = render
  const canvas = engine.getCanvasElement()
  const host = canvas.parentElement
  if (!host) return null

  // Native mount defers resize to requestIdleCallback. A continuously dragged
  // pane cannot depend on idle time; replace that observer using public APIs.
  engine.unmount()
  engine.mount(host, false)
  const layer = document.createElement('div')
  layer.className = 'vestry-workbook-cell-layer'
  host.append(layer)
  let resizePending = true
  const observer = new ResizeObserver(() => {
    resizePending = true
  })
  observer.observe(host)
  const before = engine.beginFrame$.subscribe(() => {
    if (!resizePending) return
    resizePending = false
    engine.resize()
  })
  const after = scene.afterRender$.subscribe((paintedCanvas) => {
    if (!paintedCanvas) return
    // Clip to the canvas that was actually painted, not a larger future viewport.
    layer.style.width = canvas.style.width
    layer.style.height = canvas.style.height
    onPaint(layer)
  })
  return {
    invalidate: () => scene.makeDirty(),
    dispose: () => {
      observer.disconnect()
      before.unsubscribe()
      after.unsubscribe()
      layer.remove()
    },
  }
}
