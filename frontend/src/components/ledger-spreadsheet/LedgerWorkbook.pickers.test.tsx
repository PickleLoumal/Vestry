import { readFileSync } from 'node:fs'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createContext, useContext } from 'react'
import { Subject } from 'rxjs'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { Engine, SHEET_VIEWPORT_KEY, type Canvas, type IRender } from '@univerjs/engine-render'
import type { ICellData } from '@univerjs/presets'
import type { WorkbookCellPickerProps } from './WorkbookCellPicker'
import { TRANSACTION_FIELDS } from '@/components/tool-permission/ToolPermissionCard/shared/fieldConfig'
import type { LedgerSheet } from './model'

const harness = vi.hoisted(() => ({
  create: vi.fn(),
  theme: 'light',
  freezeColumns: false,
  toggleDarkMode: vi.fn(),
  pickerRender: vi.fn(),
  rowRead: vi.fn(),
  geometryRead: vi.fn(),
  registerComponent: vi.fn(),
  attachPopup: vi.fn(),
  events: new Map<string, (event: unknown) => void>(),
}))
vi.mock('next-themes', () => ({ useTheme: () => ({ resolvedTheme: harness.theme }) }))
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
  harness.theme = 'light'
  harness.freezeColumns = false
  harness.create.mockClear()
  harness.toggleDarkMode.mockClear()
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
    harness.events.get('mutation')?.({ type: 2 })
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
        left: scrollX + (harness.freezeColumns ? 440 : 40),
        top: scrollY + 58,
        right: scrollX + (engine.width - 12) / zoom,
        bottom: scrollY + (engine.height - 12) / zoom,
      }
    },
  }
  const frozenView = {
    isActive: true,
    viewportScrollX: 0,
    get viewportScrollY() { return scrollY },
    get viewBound() { return { left: 40, top: scrollY + 58, right: 440, bottom: scrollY + engine.height - 12 } },
  }
  const sheet = {
    getRowVisible: () => rowVisible,
    getColVisible: () => true,
    getFreeze: () => ({ startRow: 1, startColumn: harness.freezeColumns ? 2 : -1, xSplit: harness.freezeColumns ? 2 : 0, ySplit: 1 }),
  }
  const worksheet = {
    getSheetId: () => sheetId,
    getSheet: () => sheet,
    getRange: (row: number, col: number, _height = 1, rangeWidth = 1) => ({
      getValues: () => { harness.rowRead(); return [rows[row]?.slice(col, col + rangeWidth).map((cell) => cell.v) ?? []] },
      getCellDatas: () => [rows[row].slice(col, col + rangeWidth)],
      setValues: (values: ICellData[][]) => write(row, col, values),
      activate: vi.fn(),
      attachPopup: harness.attachPopup,
    }),
    getDataRange: () => ({ getValues: () => rows.map((row) => row.map((cell) => cell.v)) }),
  }
  const skeleton = {
    getVisibleRanges: () => new Map([['main', bounds]]),
    getCellWithCoordByIndex: (row: number, col: number) => (harness.geometryRead(), {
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
      getViewport: (key: string) => key === SHEET_VIEWPORT_KEY.VIEW_MAIN_LEFT ? frozenView : view,
    },
    with: () => ({ getCurrentSkeleton: () => skeleton }),
  } as unknown as IRender
  harness.create.mockReturnValue({
    univer: {
      dispose: vi.fn(),
      __getInjector: () => ({ get: () => ({ getRenderById: () => renderer }) }),
    },
    univerAPI: {
      onCommandExecuted: (callback: (command: unknown) => void) => {
        harness.events.set('mutation', callback)
        return { dispose: () => harness.events.delete('mutation') }
      },
      toggleDarkMode: harness.toggleDarkMode,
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
    left: `${categoryCol * 200 + 41}px`,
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
  const content = cell.parentElement!
  const pane = content.parentElement!
  const layer = pane.parentElement!
  expect(layer.parentElement).toBe(host)
  expect(layer).toHaveStyle({ position: 'absolute', overflow: 'hidden', pointerEvents: 'none' })
  scrollX += 20
  resize(200)
  act(() => begin.next(1))
  expect(cell).toHaveStyle({ left: `${categoryCol * 200 + 41}px` })
  expect(layer).toHaveStyle({ width: '800px' })
  act(() => painted.next({} as Canvas))
  expect(cell).toHaveStyle({ left: `${categoryCol * 200 + 41}px`, clipPath: '' })
  expect(content).toHaveStyle({ transform: `translate(${-scrollX - 41}px, -59px)` })
  expect(pane).toHaveStyle({ left: '41px', top: '59px', width: '146px' })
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


it('changes the existing workbook theme without recreating it or losing edits', () => {
  const props = { initialData: {}, sheets, lookup: {}, editable: true, onReady: vi.fn() }
  const view = render(<LedgerWorkbook {...props} />)
  expect(harness.create).toHaveBeenCalledWith(expect.objectContaining({ darkMode: false }))
  write(1, 2, [{ v: 240, f: '=120+120', s: { ht: 3 } }].map(cell => [cell]))
  harness.theme = 'dark'
  view.rerender(<LedgerWorkbook {...props} />)
  expect(harness.toggleDarkMode).toHaveBeenLastCalledWith(true)
  harness.theme = 'light'
  view.rerender(<LedgerWorkbook {...props} />)
  expect(harness.toggleDarkMode).toHaveBeenLastCalledWith(false)
  expect(harness.create).toHaveBeenCalledOnce()
  expect(rows[1][2]).toEqual({ v: 240, f: '=120+120', s: { ht: 3 } })
})

// Audit only: deterministic operation counts, not browser frame timings.
it("reuses visible row content and styles on repaint and reads only newly visible rows", () => {
	const originalItems = sheets[0].items;
	const template = rows[1];
	sheets[0].items = Array.from({ length: 100 }, (_, i) => ({
		item_id: `audit-${i}`,
		status: "pending",
	})) as LedgerSheet["items"];
	rows = [
		rows[0],
		...sheets[0].items.map((item) => {
			const values = template.map((cell) => ({ ...cell }));
			values[idCol] = { v: item.item_id };
			return values;
		}),
	];
	width = 2600;
	height = 1210;
	scrollX = 0;
	bounds = {
		startRow: 1,
		endRow: 36,
		startColumn: 0,
		endColumn: fields.length - 1,
	};
	try {
		mount();
		const controls = host.querySelectorAll(
			".vestry-workbook-cell-picker",
		).length;
		harness.rowRead.mockClear();
		harness.geometryRead.mockClear();
		harness.pickerRender.mockClear();
		const observer = new MutationObserver(() => {});
		for (const element of host.querySelectorAll(".vestry-workbook-cell-picker"))
			observer.observe(element, { attributes: true });
		for (let i = 0; i < 30; i++) frame();
		expect(harness.rowRead).not.toHaveBeenCalled();
		expect(observer.takeRecords()).toHaveLength(0);
		observer.disconnect();
		console.log(
			"AUDIT_STATIC",
			JSON.stringify({
				frames: 30,
				visibleRows: 36,
				controls,
				rowReads: harness.rowRead.mock.calls.length,
				geometryReads: harness.geometryRead.mock.calls.length,
				mockedPickerRenders: harness.pickerRender.mock.calls.length,
			}),
		);
		harness.rowRead.mockClear();
		harness.geometryRead.mockClear();
		harness.pickerRender.mockClear();
		bounds = { ...bounds, startRow: 2, endRow: 37 };
		scrollY = 32;
		frame();
		console.log(
			"AUDIT_SCROLL",
			JSON.stringify({
				frames: 1,
				rowReads: harness.rowRead.mock.calls.length,
				geometryReads: harness.geometryRead.mock.calls.length,
				controls: host.querySelectorAll(".vestry-workbook-cell-picker").length,
			}),
		);
		expect(harness.rowRead).toHaveBeenCalledTimes(1);
	} finally {
		sheets[0].items = originalItems;
	}
});

it("refreshes cached values after native mutations, including formula and undo results", () => {
	mount();
	for (const label of ["Travel / Lunch", "Food / Lunch"]) {
		rows[1][categoryCol] = { v: label };
		harness.events.get("mutation")?.({ type: 2 });
		frame();
		expect(screen.getByRole("button")).toHaveTextContent(
			label === "Travel / Lunch" ? "new-category" : "lunch",
		);
	}
	rows[2][categoryCol] = { v: "Travel / Lunch" };
	[rows[1], rows[2]] = [rows[2], rows[1]];
	harness.events.get("mutation")?.({ type: 2 });
	frame();
	expect(screen.getByRole("button")).toHaveTextContent("new-category");
});


it('scrolls existing controls with one pane transform and no per-cell layout writes', () => {
  width = 3200
  height = 1210
  scrollX = 0
  bounds = { startRow: 1, endRow: 2, startColumn: 0, endColumn: fields.length - 1 }
  mount()
  const cells = Array.from(host.querySelectorAll('.vestry-workbook-cell-picker'))
  const observer = new MutationObserver(() => {})
  for (const cell of cells) observer.observe(cell, { attributes: true })
  const pane = host.querySelector('.vestry-workbook-viewport-content')!
  const paneObserver = new MutationObserver(() => {})
  paneObserver.observe(pane, { attributes: true })
  const beforeRenders = harness.pickerRender.mock.calls.length
  for (let step = 1; step <= 20; step++) {
    scrollY = step / 2
    frame()
  }
  expect(observer.takeRecords()).toHaveLength(0)
  expect(paneObserver.takeRecords()).toHaveLength(20)
  expect(harness.pickerRender).toHaveBeenCalledTimes(beforeRenders)
  expect(Array.from(host.querySelectorAll('.vestry-workbook-cell-picker'))).toEqual(cells)
  expect(pane).toHaveStyle({ transform: 'translate(-41px, -69px)' })
  observer.disconnect()
  paneObserver.disconnect()
})


it('moves frozen and scrolling panes independently without changing control identity', () => {
  harness.freezeColumns = true
  width = 2600
  scrollX = 0
  bounds = { startRow: 1, endRow: 2, startColumn: 0, endColumn: fields.length - 1 }
  mount()
  const buttons = screen.getAllByRole('button')
  const typeCell = buttons.find((button) => button.textContent?.includes(':type:'))!.closest('.vestry-workbook-cell-picker')!
  const categoryCell = buttons.find((button) => button.textContent?.includes(':category_id:'))!.closest('.vestry-workbook-cell-picker')!
  const frozenContent = typeCell.parentElement!
  const scrollingContent = categoryCell.parentElement!
  expect(frozenContent).not.toBe(scrollingContent)
  expect(host.querySelectorAll('.vestry-workbook-viewport')).toHaveLength(2)
  scrollX = 100
  scrollY = 5
  frame()
  expect(frozenContent).toHaveStyle({ transform: 'translate(-41px, -64px)' })
  expect(scrollingContent).toHaveStyle({ transform: 'translate(-541px, -64px)' })
  expect(screen.getAllByRole('button')).toEqual(buttons)
  // Removing a freeze reparents existing portal hosts instead of remounting controls.
  harness.freezeColumns = false
  frame()
  expect(host.querySelectorAll('.vestry-workbook-viewport')).toHaveLength(1)
  expect(typeCell.parentElement).toBe(categoryCell.parentElement)
  expect(new Set(screen.getAllByRole('button'))).toEqual(new Set(buttons))
})
