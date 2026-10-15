import type { IObjectMatrixPrimitiveType, IRange, IWorksheetData, ThemeService } from '@univerjs/core'
import type { IViewportInfo, UniverRenderingContext2D } from '@univerjs/engine-render'

export type RenderPane = {
  key: string
  transform: [number, number, number, number, number, number]
  clip: { left: number; top: number; width: number; height: number }
  bounds: Pick<IViewportInfo, 'viewBound' | 'viewPortPosition' | 'cacheBound' | 'cacheViewPortPosition' | 'leftOrigin' | 'topOrigin' | 'bufferEdgeX' | 'bufferEdgeY'>
}

export type SheetPaintModel = {
  unitId: string
  sheet: IWorksheetData
  styles: ReturnType<import('@univerjs/core').Styles['toJSON']>
}

export type WorkbookPaintRequest = {
  kind: 'paint'
  id: number
  revision: number
  sheetId: string
  width: number
  height: number
  dpr: number
  scaleX: number
  scaleY: number
  dark: boolean
  theme: ReturnType<ThemeService['getCurrentTheme']>
  renderConfig: UniverRenderingContext2D['renderConfig']
  rawFormula: boolean
  forceDisableGridlines: boolean
  panes: RenderPane[]
  model?: SheetPaintModel
}

export type WorkbookRenderRequest = WorkbookPaintRequest | { kind: 'fonts'; css: string; baseUrl: string; fallbackImage: ImageBitmap }
export type WorkbookRenderResponse =
  | { kind: 'ready' }
  | { kind: 'frame'; id: number; revision: number; sheetId: string; width: number; height: number; dpr: number; dark: boolean; panes: RenderPane[]; overflow: IObjectMatrixPrimitiveType<IRange>; bitmap: ImageBitmap }
  | { kind: 'error'; message: string }
