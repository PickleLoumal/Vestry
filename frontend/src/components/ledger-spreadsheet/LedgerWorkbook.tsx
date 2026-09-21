import { UniverSheetsCorePreset, getPatternPreview } from '@univerjs/preset-sheets-core'
import coreEnUS from '@univerjs/preset-sheets-core/locales/en-US'
import { UniverSheetsDataValidationPreset } from '@univerjs/preset-sheets-data-validation'
import validationEnUS from '@univerjs/preset-sheets-data-validation/locales/en-US'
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
import { ISheetCellDropdownManagerService } from '@univerjs/sheets-ui'
import { useEffect, useRef } from 'react'
import '@univerjs/preset-sheets-core/lib/index.css'
import '@univerjs/preset-sheets-data-validation/lib/index.css'
import '@univerjs/preset-sheets-filter/lib/index.css'
import '@univerjs/preset-sheets-sort/lib/index.css'
import './ledger-workbook.css'
import { WorkbookCellSelection } from './WorkbookSelections'
import type { LedgerSheet, Lookup } from './model'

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

/** The workbook owns cell editing, formulas, clipboard and undo history. */
export default function LedgerWorkbook(props: Props) {
  const container = useRef<HTMLDivElement>(null)
  const initial = useRef(props)
  const callbacks = useRef(props)
  callbacks.current = props
  const handle = useRef<LedgerWorkbookHandle | null>(null)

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
      locales: { [LocaleType.EN_US]: mergeLocales(coreEnUS, validationEnUS, filterEnUS, sortEnUS) },
      presets: [
        UniverSheetsCorePreset({
          container: mount,
          header: true,
          toolbar: true,
          ribbonType: 'simple',
          customFontFamily: {
            override: false,
            list: [{ value: 'Inter Variable', label: 'Inter', category: 'sans-serif' }],
          },
          formulaBar: true,
          disableAutoFocus: true,
        }),
        UniverSheetsDataValidationPreset({ showSearchOnDropdown: true }),
        UniverSheetsFilterPreset(),
        UniverSheetsSortPreset(),
      ],
    })
    const workbook = univerAPI.createWorkbook(initialData)
    // The lazy upstream dropdown service registers its defaults in its constructor.
    univer.__getInjector().get(ISheetCellDropdownManagerService)
    univerAPI.getComponentManager().delete('sheets.dropdown.list')
    const cellSelection = univerAPI.registerComponent('sheets.dropdown.list', WorkbookCellSelection)
    for (const definition of sheets) {
      const sheet = workbook.getSheetBySheetId(definition.id)
      if (!sheet) continue
      definition.fields.forEach((field, col) => {
        const options =
          lookup[field.key]?.map((entry) => entry.label) ??
          field.options ??
          (field.kind === 'boolean' ? ['TRUE', 'FALSE'] : undefined)
        if (!options?.length) return
        const rule = univerAPI
          .newDataValidation()
          .requireValueInList([...options])
          .setAllowInvalid(false)
          .setAllowBlank(true)
          .build()
        sheet.getRange(1, col, definition.items.length, 1).setDataValidation(rule)
      })
    }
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
    const subscription = univerAPI.addEvent(univerAPI.Event.SheetValueChanged, () =>
      callbacks.current.onChange?.()
    )
    return () => {
      subscription.dispose()
      cellSelection.dispose()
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
  }, [props.editable])
  return <div ref={container} className="vestry-ledger-workbook h-full min-h-0 w-full" />
}
