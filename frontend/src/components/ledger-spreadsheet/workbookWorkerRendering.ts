import { BooleanNumber, CommandType, IContextService, ObjectMatrix, ThemeService, type ICommandService, type Univer, type Workbook, type Worksheet } from '@univerjs/core'
import { RENDER_RAW_FORMULA_KEY, Spreadsheet, sheetContentViewportKeys, type IRender, type IViewportInfo, type UniverRenderingContext2D } from '@univerjs/engine-render'
import interFontCss from '@fontsource-variable/inter/index.css?inline'
import { toast } from 'sonner'
import type { RenderPane, SheetPaintModel, WorkbookPaintRequest, WorkbookRenderResponse } from './workbookRenderProtocol'

/** Read-only rendering projection, including the canonical display interceptors.
 * Number formats and formula results are resolved by the existing workbook;
 * the worker cannot change values or become a second command/approval owner. */
function paintModel(unit: Workbook, sheet: Worksheet): SheetPaintModel {
  const snapshot = sheet.getSnapshot()
  const cellData: SheetPaintModel['sheet']['cellData'] = {}
  sheet.getCellMatrix().forValue((row, column) => {
    const cell = sheet.getCell(row, column)
    if (!cell) return
    const cells = cellData[row] ?? (cellData[row] = {})
    cells[column] = { ...cell, s: sheet.getComposedCellStyleByCellData(row, column, cell) }
  })
  const rowData = { ...snapshot.rowData }
  for (let row = 0; row < snapshot.rowCount; row++) {
    rowData[row] = { ...rowData[row], h: sheet.getRowHeight(row),
      hd: sheet.getRowVisible(row) ? BooleanNumber.FALSE : BooleanNumber.TRUE }
  }
  return { unitId: unit.getUnitId(), sheet: { ...snapshot, cellData, rowData }, styles: unit.getStyles().toJSON() }
}

/** Worker owns cell layout/paint; native Univer retains all input and editing. */
export function bindWorkbookWorkerRendering(render: IRender, unit: Workbook, runtime: Univer, commands: ICommandService) {
  const component = render.mainComponent
  if (!(component instanceof Spreadsheet)) throw new Error('The workbook has no sheet renderer.')
  const theme = runtime.__getInjector().get(ThemeService)
  const context = runtime.__getInjector().get(IContextService)
  const toastId = `workbook-render:${unit.getUnitId()}`
  let worker: Worker | null = null
  let ready = false
  let disposed = false
  let active = true
  let failed = false
  let revision = 0
  let nextId = 0
  let inFlight = false
  let sentModel = ''
  let desiredKey = ''
  let pending: WorkbookPaintRequest | null = null
  let presented: Extract<WorkbookRenderResponse, { kind: 'frame' }> | null = null
  let panes = new Map<string, RenderPane>()
  let renderConfig: UniverRenderingContext2D['renderConfig'] | null = null

  const invalidate = () => {
    revision++
    desiredKey = ''
    component.makeForceDirty()
  }
  const fail = (error: unknown) => {
    if (disposed) return
    failed = true
    ready = false
    inFlight = false
    worker?.terminate()
    worker = null
    toast.error('Could not render spreadsheet.', {
      id: toastId, duration: Number.POSITIVE_INFINITY,
      description: error instanceof Error ? error.message : String(error),
      action: { label: 'Retry', onClick: start },
    })
  }
  const dispatch = () => {
    if (!worker || !ready || disposed || failed || !active || inFlight || !pending) return
    const request = pending
    const sheet = unit.getSheetBySheetId(request.sheetId)
    if (!sheet || request.revision !== revision) { pending = null; return }
    pending = null
    try {
      const modelKey = `${request.sheetId}:${request.revision}`
      if (sentModel !== modelKey) request.model = paintModel(unit, sheet)
      worker.postMessage(request)
      sentModel = modelKey
      inFlight = true
    } catch (error) { fail(error) }
  }
  function start() {
    if (disposed) return
    worker?.terminate()
    failed = false
    ready = false
    inFlight = false
    sentModel = ''
    pending = null
    invalidate()
    try {
      if (typeof component.setRenderDelegate !== 'function') {
        throw new Error('Restart the frontend to load the updated spreadsheet renderer.')
      }
      component.setRenderDelegate(paint)
      if (typeof OffscreenCanvas === 'undefined') throw new Error('OffscreenCanvas is required for spreadsheet rendering.')
      const instance = new Worker(new URL('./workbookRender.worker.ts', import.meta.url), { type: 'module' })
      worker = instance
      instance.onmessage = ({ data }: MessageEvent<WorkbookRenderResponse>) => {
        if (disposed || worker !== instance) {
          if (data.kind === 'frame') data.bitmap.close()
          return
        }
        if (data.kind === 'error') { fail(new Error(data.message)); return }
        if (data.kind === 'ready') { ready = true; dispatch(); return }
        inFlight = false
        const canvas = render.engine.getCanvas()
        if (data.revision === revision && data.sheetId === unit.getActiveSheet()?.getSheetId() &&
          data.dark === theme.darkMode && data.dpr === canvas.getPixelRatio() &&
          data.width === canvas.getWidth() && data.height === canvas.getHeight()) {
          presented?.bitmap.close()
          presented = data
          component.getSkeleton()?.setOverflowCache(new ObjectMatrix(data.overflow))
          toast.dismiss(toastId)
          if (active) component.makeForceDirty()
        } else data.bitmap.close()
        dispatch()
      }
      instance.onerror = (event) => { if (worker === instance) fail(new Error(event.message)) }
      instance.onmessageerror = () => { if (worker === instance) fail(new Error('Unable to receive the workbook frame.')) }
      // Univer's image placeholder is an SVG-backed HTMLImageElement. Decode it
      // where DOM images exist and transfer its pixels; the worker never needs
      // an Image constructor, including for plain-text spreadsheets.
      const fallbackImage = component.fontExtension.getFallbackImage()
      if (!fallbackImage) throw new Error('The spreadsheet image resource is unavailable.')
      void (async () => {
        if (fallbackImage instanceof HTMLImageElement) await fallbackImage.decode()
        const bitmap = await createImageBitmap(fallbackImage)
        if (disposed || worker !== instance) { bitmap.close(); return }
        instance.postMessage({ kind: 'fonts', css: interFontCss, baseUrl: document.baseURI, fallbackImage: bitmap }, [bitmap])
      })().catch((error) => { if (worker === instance) fail(error) })
    } catch (error) { fail(error) }
  }

  const paint = (ctx: UniverRenderingContext2D, info: IViewportInfo) => {
    if (!sheetContentViewportKeys.includes(info.viewportKey as typeof sheetContentViewportKeys[number])) return
    const view = render.scene.getViewport(info.viewportKey)
    if (!view?.isActive || !view.width || !view.height) return
    const m = ctx.getTransform()
    const pane: RenderPane = {
      key: info.viewportKey,
      transform: [m.a, m.b, m.c, m.d, m.e, m.f],
      clip: { left: view.left, top: view.top, width: view.width, height: view.height },
      bounds: {
        viewBound: { ...info.viewBound }, viewPortPosition: { ...info.viewPortPosition },
        cacheBound: { ...info.cacheBound }, cacheViewPortPosition: { ...info.cacheViewPortPosition },
        leftOrigin: info.leftOrigin, topOrigin: info.topOrigin,
        bufferEdgeX: info.bufferEdgeX, bufferEdgeY: info.bufferEdgeY,
      },
    }
    panes.set(pane.key, pane)
    renderConfig = { ...ctx.renderConfig }
    const frame = presented
    if (!frame || frame.revision !== revision || frame.sheetId !== unit.getActiveSheet()?.getSheetId()) return
    const previous = frame.panes.find((entry) => entry.key === pane.key)
    if (!previous) return
    // Reproject the last frame during a wheel/trackpad gesture while the next
    // frame is painting. Crop each frozen pane independently before translating.
    const transform = new DOMMatrix(pane.transform).multiply(new DOMMatrix(previous.transform).inverse())
    const clip = previous.clip
    const x = clip.left * frame.dpr
    const y = clip.top * frame.dpr
    const width = clip.width * frame.dpr
    const height = clip.height * frame.dpr
    const native = ctx._context
    native.save()
    native.setTransform(transform)
    native.imageSmoothingEnabled = false
    native.drawImage(frame.bitmap, x, y, width, height, x, y, width, height)
    native.restore()
  }
  const begin = render.engine.beginFrame$.subscribe(() => { panes = new Map() })
  const end = render.engine.endFrame$.subscribe(() => {
    if (disposed || !active || failed || panes.size === 0 || !renderConfig) return
    const sheetId = unit.getActiveSheet()?.getSheetId()
    if (!sheetId) return
    const canvas = render.engine.getCanvas()
    const { scaleX, scaleY } = render.scene.getAncestorScale()
    const next = {
      revision, sheetId, width: canvas.getWidth(), height: canvas.getHeight(), dpr: canvas.getPixelRatio(),
      scaleX, scaleY, dark: theme.darkMode,
      rawFormula: Boolean(context.getContextValue(RENDER_RAW_FORMULA_KEY)),
      forceDisableGridlines: component.forceDisableGridlines,
      panes: [...panes.values()],
    }
    const key = JSON.stringify(next)
    if (key === desiredKey) return
    desiredKey = key
    // At most one paint in flight and one latest view waiting. Never queue a
    // frame per wheel event or accumulate frames while the app is backgrounded.
    pending = { kind: 'paint', id: ++nextId, ...next, theme: theme.getCurrentTheme(), renderConfig }
    dispatch()
  })
  const mutations = commands.onCommandExecuted((command) => {
    const targetUnit = (command.params as { unitId?: string } | undefined)?.unitId
    if (targetUnit && targetUnit !== unit.getUnitId()) return
    if (command.type === CommandType.MUTATION) invalidate()
  })
  const dark = theme.darkMode$.subscribe(invalidate)
  const palette = theme.currentTheme$.subscribe(invalidate)
  const formula = context.subscribeContextValue$(RENDER_RAW_FORMULA_KEY).subscribe(invalidate)
  start()
  return {
    setActive(value: boolean) {
      active = value
      if (value) { component.makeForceDirty(); dispatch() }
    },
    dispose() {
      disposed = true
      worker?.terminate()
      worker = null
      pending = null
      presented?.bitmap.close()
      presented = null
      component.setRenderDelegate?.(null)
      begin.unsubscribe()
      end.unsubscribe()
      mutations.dispose()
      dark.unsubscribe()
      palette.unsubscribe()
      formula.unsubscribe()
      toast.dismiss(toastId)
    },
  }
}
