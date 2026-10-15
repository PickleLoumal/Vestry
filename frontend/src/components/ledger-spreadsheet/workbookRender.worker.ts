import { IContextService, LocaleType, ObjectMatrix, Styles, ThemeService, Univer, Worksheet, type IRange } from '@univerjs/core'
import { CanvasColorService, Engine, RENDER_RAW_FORMULA_KEY, Scene, Spreadsheet, SpreadsheetSkeleton, Transform } from '@univerjs/engine-render'
import type { IViewportInfo } from '@univerjs/engine-render'
import type { WorkbookPaintRequest, WorkbookRenderRequest, WorkbookRenderResponse } from './workbookRenderProtocol'

// Only the native sheet painter lives here. This projection has no command,
// formula, persistence or approval handlers and never produces ledger changes.
const runtime = new Univer({ locale: LocaleType.EN_US })
const injector = runtime.__getInjector()
const theme = injector.get(ThemeService)
const colors = injector.createInstance(CanvasColorService)
const engine = new Engine('workbook-painter', { elementWidth: 1, elementHeight: 1, dpr: 1 }, colors)
const scene = new Scene('workbook-painter', engine)
const sheetPainter = new Spreadsheet('workbook-content')
scene.addObjects([sheetPainter])
let skeleton: SpreadsheetSkeleton | null = null
let modelRevision = -1
let modelSheet = ''

const send = (message: WorkbookRenderResponse, transfer: Transferable[] = []) => {
  self.postMessage(message, { transfer })
}

async function installFonts(css: string, baseUrl: string) {
  // Use the application's actual bundled font faces, including subset ranges and
  // variable weights. Canvas text metrics must use the same font as the editor.
  const fonts = (self as unknown as { fonts: FontFaceSet }).fonts
  await Promise.all(Array.from(css.matchAll(/@font-face\s*\{([^}]+)\}/g), async ([, body]) => {
    const declarations = Object.fromEntries(Array.from(body.matchAll(/([\w-]+)\s*:\s*([^;]+);/g), ([, key, value]) => [key, value.trim()]))
    const source = declarations.src?.replace(/url\((['"]?)(.*?)\1\)/g, (_, _quote, url: string) => `url("${new URL(url, baseUrl).href}")`)
    if (!source || !declarations['font-family']) return
    const face = new FontFace(declarations['font-family'].replace(/^['"]|['"]$/g, ''), source, {
      weight: declarations['font-weight'],
      style: declarations['font-style'],
      unicodeRange: declarations['unicode-range'],
    })
    fonts.add(await face.load())
  }))
}

function paint(request: WorkbookPaintRequest) {
  // Native text-unit conversion uses the display's resolution as well as the
  // canvas backing-store ratio. Workers do not inherit devicePixelRatio.
  Object.assign(globalThis, { devicePixelRatio: request.dpr })
  theme.setTheme(request.theme)
  theme.setDarkMode(request.dark)
  injector.get(IContextService).setContextValue(RENDER_RAW_FORMULA_KEY, request.rawFormula)
  if (request.model) {
    skeleton?.dispose()
    const styles = new Styles(request.model.styles)
    const worksheet = new Worksheet(request.model.unitId, request.model.sheet, styles)
    skeleton = injector.createInstance(SpreadsheetSkeleton, worksheet, styles)
    skeleton.setScene(scene)
    sheetPainter.updateSkeleton(skeleton)
    modelRevision = request.revision
    modelSheet = request.sheetId
  }
  if (!skeleton || modelRevision !== request.revision || modelSheet !== request.sheetId) {
    throw new Error('Workbook paint model is out of date.')
  }
  scene.transformByState({ scaleX: request.scaleX, scaleY: request.scaleY })
  if (skeleton.scaleX !== request.scaleX || skeleton.scaleY !== request.scaleY) {
    skeleton.setScale(request.scaleX, request.scaleY)
  }
  sheetPainter.setForceDisableGridlines(request.forceDisableGridlines)
  engine.getCanvas().setSize(request.width, request.height, request.dpr)
  const context = engine.getCanvas().getContext()
  context.renderConfig = request.renderConfig
  for (const pane of request.panes) {
    context.save()
    context.setTransform(request.dpr, 0, 0, request.dpr, 0, 0)
    context.beginPath()
    context.rect(pane.clip.left, pane.clip.top, pane.clip.width, pane.clip.height)
    context.clip()
    context.setTransform(...pane.transform)
    // Native layout, overflow, rich text, borders and gridlines. Disabling its
    // DOM canvas cache here leaves rasterization entirely on OffscreenCanvas.
    const bounds: IViewportInfo = {
      ...pane.bounds,
      viewportKey: pane.key,
      diffBounds: [], diffCacheBounds: [], diffX: 0, diffY: 0,
      isDirty: 1, isForceDirty: true, shouldCacheUpdate: 1,
      sceneTrans: new Transform(),
    }
    sheetPainter.render(context, bounds)
    context.restore()
  }
  const canvas = engine.getCanvasElement() as unknown as OffscreenCanvas
  const overflow = new ObjectMatrix<IRange>()
  const visibleRanges = [...skeleton.getVisibleRanges().values()]
  skeleton.overflowCache.forValue((row, column, range) => {
    if (visibleRanges.some((visible) => row >= visible.startRow && row <= visible.endRow &&
      range.endColumn >= visible.startColumn && range.startColumn <= visible.endColumn)) {
      overflow.setValue(row, column, range)
    }
  })
  const bitmap = canvas.transferToImageBitmap()
  send({ kind: 'frame', id: request.id, revision: request.revision, sheetId: request.sheetId,
    width: request.width, height: request.height, dpr: request.dpr, dark: request.dark,
    panes: request.panes, overflow: overflow.getData(), bitmap }, [bitmap])
}

self.onmessage = ({ data }: MessageEvent<WorkbookRenderRequest>) => {
  if (data.kind === 'fonts') {
    sheetPainter.fontExtension.setFallbackImage(data.fallbackImage)
    void installFonts(data.css, data.baseUrl).then(() => send({ kind: 'ready' })).catch(fail)
    return
  }
  try { paint(data) } catch (error) { fail(error) }
}

function fail(error: unknown) {
  send({ kind: 'error', message: error instanceof Error ? error.message : 'Workbook drawing failed.' })
}
