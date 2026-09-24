import { getPatternPreview } from '@univerjs/preset-sheets-core'
import coreEnUS from '@univerjs/preset-sheets-core/locales/en-US'
import { UniverSheetsFilterPreset } from '@univerjs/preset-sheets-filter'
import filterEnUS from '@univerjs/preset-sheets-filter/locales/en-US'
import { UniverSheetsSortPreset } from '@univerjs/preset-sheets-sort'
import sortEnUS from '@univerjs/preset-sheets-sort/locales/en-US'
import {
  type IWorkbookData,
  LocaleType,
  createUniver,
  defaultTheme,
  mergeLocales,
} from '@univerjs/presets'
import { IRenderManagerService, type IRender } from '@univerjs/engine-render'
import { SheetSkeletonManagerService, getViewportByCell } from '@univerjs/sheets-ui'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { toast } from 'sonner'
import '@univerjs/preset-sheets-core/lib/index.css'
import '@univerjs/preset-sheets-filter/lib/index.css'
import '@univerjs/preset-sheets-sort/lib/index.css'
import './ledger-workbook.css'
import {
  WorkbookCellPicker,
  type WorkbookCellPickerProps,
  hasWorkbookPicker,
} from './WorkbookCellPicker'
import type { LedgerSheet, Lookup } from './model'
import { workbookCorePreset } from './workbookCorePreset'
import { bindWorkbookViewport } from './workbookViewport'

export type LedgerWorkbookHandle = {
  read: () => Promise<IWorkbookData>
  setEditable: (editable: boolean) => void
}

type Props = {
  initialData: Partial<IWorkbookData>
  sheets: LedgerSheet[]
  lookup: Lookup
  editable: boolean
  onReady: (handle: LedgerWorkbookHandle | null) => void
  onChange?: () => void
}

type PickerCell = {
  element: HTMLDivElement
  props: WorkbookCellPickerProps
  zoom: number
  row: number
  signature: string
  selectCell: () => void
}

/** The workbook owns cell editing, formulas, clipboard and undo history. */
export default function LedgerWorkbook(props: Props) {
  const container = useRef<HTMLDivElement>(null)
  const initial = useRef(props)
  const callbacks = useRef(props)
  callbacks.current = props
  const handle = useRef<LedgerWorkbookHandle | null>(null)
  const [pickers, setPickers] = useState<Map<string, PickerCell>>(() => new Map())
  const refreshPickers = useRef<() => void>(() => {})

  useEffect(() => {
    if (!container.current) return
    const mount = document.createElement('div')
    mount.className = 'h-full w-full'
    container.current.append(mount)
    const { initialData, sheets, lookup } = initial.current
    const { univer, univerAPI } = createUniver({
      locale: LocaleType.EN_US,
      // Vestry's primary is #3b4a63 (src/index.css); the remaining stops are its tints.
      theme: {
        ...defaultTheme,
        primary: {
          50: '#f5f6f8',
          100: '#e9edf2',
          200: '#ccd4e0',
          300: '#a6b3c7',
          400: '#71839f',
          500: '#3b4a63',
          600: '#344157',
          700: '#2c374a',
          800: '#252e3d',
          900: '#1e2531',
        },
        gray: {
          50: '#fafafa',
          100: '#f4f4f5',
          200: '#e4e4e7',
          300: '#d4d4d8',
          400: '#a1a1aa',
          500: '#71717a',
          600: '#52525b',
          700: '#3f3f46',
          800: '#27272a',
          900: '#18181b',
        },
      },
      locales: {
        [LocaleType.EN_US]: mergeLocales(coreEnUS, filterEnUS, sortEnUS),
      },
      presets: [workbookCorePreset(mount), UniverSheetsFilterPreset(), UniverSheetsSortPreset()],
    })
    const workbook = univerAPI.createWorkbook(initialData)
    const cells = new Map<string, PickerCell>()
    const definitions = new Map(
      sheets.map((definition) => [
        definition.id,
        {
          ...definition,
          itemsById: new Map(definition.items.map((item) => [item.item_id, item])),
        },
      ])
    )
    let viewport: ReturnType<typeof bindWorkbookViewport> = null
    const syncPickers = (layer: HTMLDivElement, render: IRender) => {
      const worksheet = workbook.getActiveSheet()
      const definition = definitions.get(worksheet.getSheetId())
      const skeleton = render.with(SheetSkeletonManagerService).getCurrentSkeleton()
      const keep = new Set<string>()
      let changed = false
      if (definition && skeleton) {
        const sheet = worksheet.getSheet()
        const { scaleX, scaleY } = render.scene.getAncestorScale()
        for (const bounds of skeleton.getVisibleRanges().values()) {
          for (let row = Math.max(1, bounds.startRow); row <= bounds.endRow; row++) {
            if (!sheet.getRowVisible(row)) continue
            const rowValues = worksheet
              .getRange(row, 0, 1, definition.fields.length + 1)
              .getValues()[0]
            const itemId = String(rowValues?.[definition.fields.length] ?? '')
            const item = definition.itemsById.get(itemId)
            if (!item) continue
            const values = Object.fromEntries(
              definition.fields.map((field, col) => {
                const raw = rowValues[col]
                const text =
                  field.kind === 'date' && typeof raw === 'number'
                    ? getPatternPreview('yyyy-mm-dd', raw).result
                    : String(raw ?? '')
                const option = lookup[field.key]?.find(
                  (choice) => choice.label === text || choice.id === text
                )
                return [field.key, option?.id ?? text]
              })
            )
            const disabled = !callbacks.current.editable || item.status !== 'pending'
            // Geometry never remounts controls or rebuilds their React state.
            const signature = JSON.stringify([values, disabled, scaleX])
            for (
              let column = Math.max(0, bounds.startColumn);
              column <= Math.min(bounds.endColumn, definition.fields.length - 1);
              column++
            ) {
              const field = definition.fields[column]
              if (!sheet.getColVisible(column) || !hasWorkbookPicker(field)) continue
              if (
                (values.type === 'transfer' && ['category_id', 'tags'].includes(field.key)) ||
                (values.type &&
                  values.type !== 'transfer' &&
                  field.key === 'destination_account_id')
              )
                continue
              const view = getViewportByCell(row, column, render.scene, sheet)
              if (!view?.isActive) continue
              const geometry = skeleton.getCellWithCoordByIndex(row, column)
              const left = (geometry.startX - view.viewportScrollX) * scaleX
              const top = (geometry.startY - view.viewportScrollY) * scaleY
              const right = (geometry.endX - view.viewportScrollX) * scaleX
              const bottom = (geometry.endY - view.viewportScrollY) * scaleY
              // The native viewport's painted bounds account for frozen panes,
              // headers, scrollbars, zoom and partially visible cells.
              const clip = {
                left: Math.max(0, (view.viewBound.left - view.viewportScrollX) * scaleX),
                top: Math.max(0, (view.viewBound.top - view.viewportScrollY) * scaleY),
                right: Math.min(
                  render.engine.width,
                  (view.viewBound.right - view.viewportScrollX) * scaleX
                ),
                bottom: Math.min(
                  render.engine.height,
                  (view.viewBound.bottom - view.viewportScrollY) * scaleY
                ),
              }
              if (
                right <= clip.left ||
                bottom <= clip.top ||
                left >= clip.right ||
                top >= clip.bottom
              )
                continue
              const key = `${definition.id}:${itemId}:${field.key}`
              if (keep.has(key)) continue
              keep.add(key)
              let cell = cells.get(key)
              if (!cell) {
                const element = document.createElement('div')
                element.className = 'vestry-workbook-cell-picker'
                layer.append(element)
                const newCell: PickerCell = {
                  element,
                  row,
                  signature,
                  zoom: scaleX,
                  selectCell: () => worksheet.getRange(newCell.row, column).activate(),
                  props: {
                    field,
                    values,
                    disabled,
                    onChange: (patch) => {
                      try {
                        if (newCell.props.disabled || !callbacks.current.editable)
                          throw new Error('This proposal is read-only.')
                        const currentRow = worksheet
                          .getDataRange()
                          .getValues()
                          .findIndex(
                            (rowCells) =>
                              String(rowCells[definition.fields.length] ?? '') === itemId
                          )
                        if (currentRow < 1)
                          throw new Error('This proposal row changed. Reopen its picker.')
                        const range = worksheet.getRange(currentRow, 0, 1, definition.fields.length)
                        const next = range.getCellDatas()[0].map((entry) => entry ?? {})
                        for (const [key, value] of Object.entries(patch)) {
                          const col = definition.fields.findIndex((entry) => entry.key === key)
                          if (col < 0) continue
                          const label =
                            lookup[key]?.find((entry) => entry.id === value)?.label ?? value
                          next[col] = { ...next[col], v: label, t: 1, f: null, si: null }
                        }
                        range.setValues([next])
                      } catch (error) {
                        toast.error(
                          error instanceof Error ? error.message : 'Unable to update this cell.'
                        )
                      }
                    },
                  },
                }
                cell = newCell
                cells.set(key, cell)
                changed = true
              }
              cell.row = row
              if (cell.signature !== signature) {
                cell.signature = signature
                cell.props = { ...cell.props, values, disabled }
                cell.zoom = scaleX
                changed = true
              }
              const style = cell.element.style
              style.left = `${left + 1}px`
              style.top = `${top + 1}px`
              style.width = `${Math.max(0, right - left - 2)}px`
              style.height = `${Math.max(0, bottom - top - 2)}px`
              style.clipPath = `inset(${Math.max(0, clip.top - top)}px ${Math.max(0, right - clip.right)}px ${Math.max(0, bottom - clip.bottom)}px ${Math.max(0, clip.left - left)}px)`
            }
          }
        }
      }
      for (const [key, cell] of cells) {
        if (keep.has(key)) continue
        cell.element.remove()
        cells.delete(key)
        changed = true
      }
      if (changed) setPickers(new Map(cells))
    }
    const bindViewport = () => {
      if (viewport) return
      const render = univer
        .__getInjector()
        .get(IRenderManagerService)
        .getRenderById(workbook.getId())
      if (render) viewport = bindWorkbookViewport(render, (layer) => syncPickers(layer, render))
      viewport?.invalidate()
    }
    const lifecycle = univerAPI.addEvent(univerAPI.Event.LifeCycleChanged, bindViewport)
    bindViewport()
    refreshPickers.current = () => viewport?.invalidate()
    handle.current = {
      read: async () => {
        // Finishing the editor and waiting for formula application are both upstream APIs.
        await workbook.endEditingAsync(true)
        await univerAPI.getFormula().onCalculationResultApplied(10_000)
        const snapshot = workbook.save()
        for (const definition of sheets) {
          const cells = snapshot.sheets[definition.id]?.cellData
          if (!cells) continue
          definition.fields.forEach((field, col) => {
            if (field.kind !== 'date') return
            for (const row of Object.values(cells)) {
              const cell = row[col]
              if (cell && typeof cell.v === 'number' && cell.t !== 4) {
                // Univer edits dates as Excel serials; its formatter supplies the ledger date.
                cell.v = getPatternPreview('yyyy-mm-dd', cell.v).result
                cell.t = 1
              }
            }
          })
        }
        return snapshot
      },
      setEditable: (editable) => {
        workbook.setEditable(editable)
      },
    }
    handle.current.setEditable(callbacks.current.editable)
    callbacks.current.onReady(handle.current)
    const subscription = univerAPI.addEvent(univerAPI.Event.SheetValueChanged, () => {
      callbacks.current.onChange?.()
      viewport?.invalidate()
    })
    return () => {
      subscription.dispose()
      lifecycle.dispose()
      viewport?.dispose()
      cells.clear()
      setPickers(new Map())
      callbacks.current.onReady(null)
      handle.current = null
      // Univer owns a nested React root. Dispose outside the parent's commit;
      // each mount has its own host so StrictMode remounts cannot share a root.
      mount.remove()
      queueMicrotask(() => univer.dispose())
    }
  }, [])

  useEffect(() => {
    handle.current?.setEditable(props.editable)
    refreshPickers.current()
  }, [props.editable])
  return (
    <>
      <div ref={container} className="vestry-ledger-workbook h-full min-h-0 w-full" />
      {Array.from(pickers, ([key, picker]) =>
        createPortal(
          <div
            className="vestry-workbook-cell-picker-content"
            onPointerDownCapture={(event) => {
              // Portalled menu events must not move the sheet selection again.
              if (event.currentTarget.contains(event.target as Node)) picker.selectCell()
            }}
            style={{
              transform: `scale(${picker.zoom})`,
              width: `${100 / picker.zoom}%`,
              height: `${100 / picker.zoom}%`,
            }}
          >
            <WorkbookCellPicker {...picker.props} />
          </div>,
          picker.element,
          key
        )
      )}
    </>
  )
}
