import { readFileSync } from 'node:fs'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createContext, useContext } from 'react'
import { Subject } from 'rxjs'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { Engine, type Canvas, type IRender } from '@univerjs/engine-render'
import type { ICellData } from '@univerjs/presets'
import type { WorkbookCellPickerProps } from './WorkbookCellPicker'
import { TRANSACTION_FIELDS } from '@/components/tool-permission/ToolPermissionCard/shared/fieldConfig'
import type { LedgerSheet } from './model'

const harness = vi.hoisted(() => ({
  create: vi.fn(),
  pickerRender: vi.fn(),
  registerComponent: vi.fn(),
  attachPopup: vi.fn(),
  events: new Map<string, (event: unknown) => void>(),
}))
const AppContext = createContext('missing')
vi.mock('./WorkbookCellPicker', async (original) => ({
  ...(await original<typeof import('./WorkbookCellPicker')>()),
  WorkbookCellPicker: ({ onChange, values, field, disabled }: WorkbookCellPickerProps) => {
    harness.pickerRender()
    return (
      <button
        type="button"
        disabled={disabled}
        onClick={() => onChange({ category_id: 'new-category' })}
      >
        {useContext(AppContext)}:{field.key}:{values.category_id}
      </button>
    )
  },
}))
vi.mock('@univerjs/presets', async (original) => ({
  ...(await original<typeof import('@univerjs/presets')>()),
  createUniver: harness.create,
}))
vi.mock('@univerjs/preset-sheets-filter', () => ({
  UniverSheetsFilterPreset: () => ({ plugins: [] }),
}))
vi.mock('@univerjs/preset-sheets-sort', () => ({ UniverSheetsSortPreset: () => ({ plugins: [] }) }))
import LedgerWorkbook from './LedgerWorkbook'

const fields = TRANSACTION_FIELDS
const idCol = fields.length
const categoryCol = fields.findIndex((field) => field.key === 'category_id')
const sheets: LedgerSheet[] = [
  {
    id: 'create_transaction',
    name: 'Transactions',
    fields,
    items: ['a', 'b'].map((id) => ({ item_id: id, status: 'pending' })) as LedgerSheet['items'],
  },
]
let rows: ICellData[][]
let write: ReturnType<typeof vi.fn>
let bounds: { startRow: number; endRow: number; startColumn: number; endColumn: number }
let zoom: number
let scrollX: number
let scrollY: number
let rowVisible: boolean
let sheetId: string
let host: HTMLDivElement
let canvas: HTMLCanvasElement
let style: HTMLStyleElement
let width: number
let height: number
let engine: Engine
let renderer: IRender
let begin: Subject<number>
let painted: Subject<Canvas | null>
let observers: Set<{ callback: ResizeObserverCallback; targets: Set<Element> }>
const styles = readFileSync('src/components/ledger-spreadsheet/ledger-workbook.css', 'utf8')

beforeEach(() => {
  harness.events.clear()
  harness.pickerRender.mockClear()
  harness.registerComponent.mockClear()
  harness.attachPopup.mockClear()
  observers = new Set()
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
    'requestIdleCallback',
    vi.fn(() => 1)
  )
  vi.stubGlobal('cancelIdleCallback', vi.fn())
  bounds = { startRow: 1, endRow: 1, startColumn: categoryCol, endColumn: categoryCol }
  zoom = 1
  scrollX = categoryCol * 200
  scrollY = 0
  rowVisible = true
  sheetId = 'create_transaction'
  width = 800
  height = 600
  rows = [
    fields.map((field) => ({ v: field.label })),
    ...['a', 'b'].map((id) => {
      const row = fields.map((): ICellData => ({ v: '' }))
      row[1] = { v: 'expense' }
      row[2] = { v: 100, f: '=50+50', s: { ht: 3 } }
      row[categoryCol] = { v: 'Food / Lunch' }
      row[idCol] = { v: id }
      return row
    }),
  ]
  write = vi.fn((row: number, col: number, values: ICellData[][]) => {
    values[0].forEach((cell, i) => {
      rows[row][col + i] = cell
    })
    harness.events.get('SheetValueChanged')?.({})
  })
  style = document.createElement('style')
  style.textContent = styles
  document.head.append(style)
  host = document.createElement('div')
  host.style.position = 'relative'
  document.body.append(host)
  canvas = document.createElement('canvas')
  // No cell may measure screen coordinates, even when the panel moves.
  canvas.getBoundingClientRect = vi.fn(() => {
    throw new Error('Unexpected screen-coordinate read')
  })
  begin = new Subject()
  painted = new Subject()
  engine = Object.create(Engine.prototype) as Engine
  Object.assign(engine, {
    beginFrame$: begin,
    getCanvasElement: () => canvas,
    resize: () => {
      canvas.style.width = `${width}px`
      canvas.style.height = `${height}px`
    },
  })
  Object.defineProperties(engine, {
    width: { get: () => Number.parseFloat(canvas.style.width) },
    height: { get: () => Number.parseFloat(canvas.style.height) },
  })
  engine.mount(host)
  const view = {
    isActive: true,
    get viewportScrollX() {
      return scrollX
    },
    get viewportScrollY() {
      return scrollY
    },
    get viewBound() {
      return {
        left: scrollX + 40,
        top: scrollY + 58,
        right: scrollX + (engine.width - 12) / zoom,
        bottom: scrollY + (engine.height - 12) / zoom,
      }
    },
  }
  const sheet = {
    getRowVisible: () => rowVisible,
    getColVisible: () => true,
    getFreeze: () => ({ startRow: 1, startColumn: -1, xSplit: 0, ySplit: 1 }),
  }
  const worksheet = {
    getSheetId: () => sheetId,
    getSheet: () => sheet,
    getRange: (row: number, col: number, _height = 1, rangeWidth = 1) => ({
      getValues: () => [rows[row]?.slice(col, col + rangeWidth).map((cell) => cell.v) ?? []],
      getCellDatas: () => [rows[row].slice(col, col + rangeWidth)],
      setValues: (values: ICellData[][]) => write(row, col, values),
      activate: vi.fn(),
      attachPopup: harness.attachPopup,
    }),
    getDataRange: () => ({ getValues: () => rows.map((row) => row.map((cell) => cell.v)) }),
  }
  const skeleton = {
    getVisibleRanges: () => new Map([['main', bounds]]),
    getCellWithCoordByIndex: (row: number, col: number) => ({
      startX: col * 200 + 40,
      endX: col * 200 + 240,
      startY: row * 32 + 26,
      endY: row * 32 + 58,
    }),
  }
  renderer = {
    engine,
    scene: {
      afterRender$: painted,
      makeDirty: vi.fn(),
      getAncestorScale: () => ({ scaleX: zoom, scaleY: zoom }),
      getViewport: () => view,
    },
    with: () => ({ getCurrentSkeleton: () => skeleton }),
  } as unknown as IRender
  harness.create.mockReturnValue({
    univer: {
      dispose: vi.fn(),
      __getInjector: () => ({ get: () => ({ getRenderById: () => renderer }) }),
    },
    univerAPI: {
      createWorkbook: () => ({
        getId: () => 'workbook',
        getActiveSheet: () => worksheet,
        setEditable: vi.fn(),
      }),
      registerComponent: harness.registerComponent,
      Event: { LifeCycleChanged: 'LifeCycleChanged', SheetValueChanged: 'SheetValueChanged' },
      addEvent: (name: string, callback: (event: unknown) => void) => {
        harness.events.set(name, callback)
        return { dispose: () => harness.events.delete(name) }
      },
    },
  })
})
afterEach(() => {
  cleanup()
  engine.unmount()
  host.remove()
  style.remove()
  vi.unstubAllGlobals()
})

function frame() {
  act(() => {
    begin.next(1)
    painted.next({} as Canvas)
  })
}
function mount(editable = true) {
  const onChange = vi.fn()
  render(
    <AppContext.Provider value="app-provider">
      <LedgerWorkbook
        initialData={{}}
        sheets={sheets}
        lookup={{
          category_id: [
            { id: 'lunch', label: 'Food / Lunch' },
            { id: 'new-category', label: 'Travel / Lunch' },
          ],
        }}
        editable={editable}
        onReady={() => {}}
        onChange={onChange}
      />
    </AppContext.Provider>
  )
  frame()
  return onChange
}
function resize(nextWidth: number) {
  width = nextWidth
  for (const observer of observers)
    if (observer.targets.has(host)) observer.callback([], {} as ResizeObserver)
}

it('mounts the shared controls before clicking and preserves providers and workbook saving', () => {
  const onChange = mount()
  const button = screen.getByRole('button', { name: 'app-provider:category_id:lunch' })
  expect(button).toBeVisible()
  expect(button.closest('.vestry-workbook-cell-picker')).toHaveStyle({
    left: '41px',
    top: '59px',
    width: '198px',
    height: '30px',
  })
  fireEvent.click(button)
  expect(rows[1][categoryCol].v).toBe('Travel / Lunch')
  expect(rows[1][2]).toEqual({ v: 100, f: '=50+50', s: { ht: 3 } })
  expect(onChange).toHaveBeenCalledOnce()
  frame()
  expect(
    screen.getByRole('button', { name: 'app-provider:category_id:new-category' })
  ).toBeVisible()
})

it('writes to the same proposal ID when rows move before rendering', () => {
  mount()
  ;[rows[1], rows[2]] = [rows[2], rows[1]]
  fireEvent.click(screen.getByRole('button'))
  expect(rows[1][categoryCol].v).toBe('Food / Lunch')
  expect(rows[2][categoryCol].v).toBe('Travel / Lunch')
})

it('retains disabled controls in read-only tables', () => {
  mount(false)
  expect(screen.getByRole('button')).toBeDisabled()
  fireEvent.click(screen.getByRole('button'))
  expect(write).not.toHaveBeenCalled()
})

it('uses one layer and no popup or per-cell layout subscription while resizing', () => {
  bounds = { startRow: 1, endRow: 2, startColumn: 0, endColumn: fields.length - 1 }
  scrollX = 0
  width = 3200
  mount()
  const buttons = screen.getAllByRole('button')
  const renderCount = harness.pickerRender.mock.calls.length
  for (let width = 3100; width >= 2600; width -= 10) {
    resize(width)
    frame()
    expect(canvas.style.width).toBe(`${width}px`)
    expect(document.querySelector('.vestry-workbook-cell-layer')).toHaveStyle({
      width: `${width}px`,
    })
  }
  expect(screen.getAllByRole('button')).toEqual(buttons)
  expect(harness.pickerRender).toHaveBeenCalledTimes(renderCount)
  expect(document.querySelectorAll('.vestry-workbook-cell-layer')).toHaveLength(1)
  expect(harness.attachPopup).not.toHaveBeenCalled()
  expect(harness.registerComponent).not.toHaveBeenCalled()
  expect(canvas.getBoundingClientRect).not.toHaveBeenCalled()
  expect([...observers].filter((o) => o.targets.has(host))).toHaveLength(1)
  expect(window.requestIdleCallback).not.toHaveBeenCalled()
})

it('updates controls only from painted geometry and clips to the native viewport', () => {
  mount()
  const button = screen.getByRole('button')
  const cell = button.closest('.vestry-workbook-cell-picker')!
  const layer = cell.parentElement!
  expect(layer.parentElement).toBe(host)
  expect(layer).toHaveStyle({ position: 'absolute', overflow: 'hidden', pointerEvents: 'none' })
  scrollX += 20
  resize(200)
  act(() => begin.next(1))
  expect(cell).toHaveStyle({ left: '41px' })
  expect(layer).toHaveStyle({ width: '800px' })
  act(() => painted.next({} as Canvas))
  expect(cell).toHaveStyle({ left: '21px', clipPath: 'inset(0px 32px 0px 20px)' })
  expect(layer).toHaveStyle({ width: '200px' })
  expect(screen.getByRole('button')).toBe(button)
})

it('virtualizes filtered rows and other sheets and scales with native zoom', () => {
  mount()
  zoom = 0.75
  frame()
  expect(screen.getByRole('button').parentElement).toHaveStyle({ transform: 'scale(0.75)' })
  rowVisible = false
  frame()
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
  rowVisible = true
  frame()
  expect(screen.getByRole('button')).toBeVisible()
  sheetId = 'plain-csv'
  frame()
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})
