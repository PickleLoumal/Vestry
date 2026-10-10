import { asRecord } from '@/components/tool-permission/ToolPermissionCard/shared/formatters'
import { editableFieldsForItem } from '@/components/tool-permission/ToolPermissionCard/shared/fieldConfig'
import type { ProposalFieldConfig } from '@/components/tool-permission/ToolPermissionCard/shared/types'
import type {
  ProposalGroupView,
  ProposalItemView,
} from '@/components/tool-permission/proposals/types'
import type { ICellData, IWorkbookData } from '@univerjs/presets'

export type Lookup = Record<string, { id: string; label: string }[]>
export type LedgerSheet = {
  id: string
  name: string
  fields: readonly ProposalFieldConfig[]
  items: ProposalItemView[]
}
export type LedgerPatch = { itemId: string; patch: Record<string, unknown> }

const names: Record<string, string> = {
  create_transaction: 'Transactions',
  revise_transaction: 'Transaction changes',
  create_subscription: 'Subscriptions',
  update_subscription: 'Subscription changes',
  create_installment: 'Installments',
}

export function proposalRowValues(item: ProposalItemView): Record<string, unknown> {
  return item.action_type === 'revise_transaction'
    ? asRecord(item.current_revision.details.after)
    : item.current_revision.payload
}

export function proposalSheets(groups: readonly ProposalGroupView[]): LedgerSheet[] {
  return Object.entries(names).flatMap(([action, name]) => {
    const items = groups.flatMap((group) =>
      group.items
        .filter((item) => item.action_type === action)
        .sort((a, b) => a.display_order - b.display_order)
    )
    return items.length
      ? [{ id: action, name, items, fields: editableFieldsForItem(items[0]) }]
      : []
  })
}

function displayValue(
  value: unknown,
  field: ProposalFieldConfig,
  lookup: Lookup
): string | number | boolean {
  const option = lookup[field.key]?.find((entry) => entry.id === value)
  if (option) return option.label
  if (value == null) return ''
  if (field.kind === 'json') return JSON.stringify(value)
  if (field.kind === 'tags') return Array.isArray(value) ? value.join(', ') : String(value)
  // Numeric cells let SUM/range formulas work. Keep strings that cannot round-trip
  // through a spreadsheet number, and never patch unchanged source amounts.
  if (field.kind === 'number' && typeof value === 'string') {
    const normalized = value
      .trim()
      .replace(/^\+/, '')
      .replace(/(\.\d*?)0+$/, '$1')
      .replace(/\.$/, '')
    const number = Number(normalized)
    if (
      Number.isFinite(number) &&
      Math.abs(number) <= Number.MAX_SAFE_INTEGER &&
      String(number) === normalized
    )
      return number
  }
  if (typeof value === 'number' || typeof value === 'boolean') return value
  return String(value)
}

export function proposalWorkbook(
  group: Pick<ProposalGroupView, 'group_id' | 'title'>,
  sheets: LedgerSheet[],
  lookup: Lookup
): Partial<IWorkbookData> {
  return {
    id: group.group_id,
    name: group.title || 'Ledger draft',
    sheetOrder: sheets.map((sheet) => sheet.id),
    sheets: Object.fromEntries(
      sheets.map((sheet) => {
        const cellData: Record<number, Record<number, ICellData>> = {
          0: Object.fromEntries(
            [...sheet.fields.map((field) => field.label), 'Proposal ID'].map((label, col) => [
              col,
              { v: label, s: { bl: 0, bg: { rgb: '#f4f4f5' }, cl: { rgb: '#52525b' } } },
            ])
          ),
        }
        sheet.items.forEach((item, index) => {
          cellData[index + 1] = Object.fromEntries(
            sheet.fields.map((field, col) => [
              col,
              {
                v: displayValue(proposalRowValues(item)[field.key], field, lookup),
                ...(field.kind === 'number' ? { s: { ht: 3 } } : {}),
              },
            ])
          )
          cellData[index + 1][sheet.fields.length] = { v: item.item_id }
        })
        return [
          sheet.id,
          {
            id: sheet.id,
            name: sheet.name,
            rowCount: Math.max(100, sheet.items.length + 20),
            columnCount: sheet.fields.length + 1,
            cellData,
            defaultStyle: {
              ff: 'Inter Variable',
              fs: 10,
              cl: { rgb: '#18181b' },
              vt: 2,
              pd: { l: 8, r: 8, t: 2, b: 2 },
            },
            defaultColumnWidth: 160,
            defaultRowHeight: 32,
            rowData: { 0: { h: 32 } },
            rowHeader: { width: 40 },
            columnHeader: { height: 26 },
            gridlinesColor: '#ededf0',
            columnData: {
              ...Object.fromEntries(
                sheet.fields.map((field, col) => [
                  col,
                  {
                    w:
                      field.kind === 'number'
                        ? 136
                        : field.key === 'description' ||
                            field.key.endsWith('account_id') ||
                            field.key === 'category_id'
                          ? 208
                          : 152,
                  },
                ])
              ),
              [sheet.fields.length]: { hd: 1 },
            },
            freeze: { startRow: 1, startColumn: -1, xSplit: 0, ySplit: 1 },
          },
        ]
      })
    ),
  }
}

function parseValue(
  cell: ICellData | undefined,
  field: ProposalFieldConfig,
  lookup: Lookup
): unknown {
  const value = cell?.v
  if (cell?.t === 4 || (cell?.f && (value == null || String(value).startsWith('#')))) {
    throw new Error(`${field.label}: fix the formula before confirming.`)
  }
  const text = String(value ?? '').trim()
  if (!text) return field.kind === 'tags' ? [] : null
  if (lookup[field.key]) {
    const match = lookup[field.key].find((option) => option.label === text || option.id === text)
    if (!match) throw new Error(`${field.label}: choose an entry from the dropdown.`)
    return match.id
  }
  if (field.kind === 'number') {
    if (
      !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text) ||
      !Number.isFinite(Number(text))
    ) {
      throw new Error(`${field.label}: enter a valid number.`)
    }
    return text
  }
  if (field.kind === 'boolean') {
    if (!['true', 'false', '1', '0'].includes(text.toLowerCase()))
      throw new Error(`${field.label}: choose TRUE or FALSE.`)
    return text.toLowerCase() === 'true' || text === '1'
  }
  if (field.kind === 'json') {
    try {
      return JSON.parse(text)
    } catch {
      throw new Error(`${field.label}: enter valid JSON.`)
    }
  }
  if (field.kind === 'tags')
    return text
      .split(',')
      .map((tag) => tag.trim())
      .filter(Boolean)
  if (field.options && !field.options.includes(text))
    throw new Error(`${field.label}: choose an entry from the dropdown.`)
  return text
}

/** IDs travel with whole-row sorts. Never infer ledger identity from a displayed row number. */
export function workbookPatches(
  snapshot: IWorkbookData,
  sheets: LedgerSheet[],
  lookup: Lookup
): LedgerPatch[] {
  const patches: LedgerPatch[] = []
  for (const sheet of sheets) {
    const data = snapshot.sheets[sheet.id]?.cellData
    if (!data) throw new Error(`Restore the ${sheet.name} sheet before confirming.`)
    sheet.fields.forEach((field, col) => {
      if (data[0]?.[col]?.v !== field.label)
        throw new Error('Keep the ledger column headings unchanged.')
    })
    const remaining = new Map(sheet.items.map((item) => [item.item_id, item]))
    for (const [rowNumber, rawCells] of Object.entries(data)) {
      const cells = rawCells as Record<number, ICellData | undefined>
      if (rowNumber === '0') continue
      const id = String(cells[sheet.fields.length]?.v ?? '')
      if (!id && Object.values(cells).every((cell) => cell?.v == null || cell.v === '')) continue
      const item = remaining.get(id)
      if (!item)
        throw new Error(
          'A row has a missing or duplicate proposal ID. Undo the row change before confirming.'
        )
      remaining.delete(id)
      const patch: Record<string, unknown> = {}
      const originalValues = proposalRowValues(item)
      sheet.fields.forEach((field, col) => {
        const cell = cells[col]
        const original = originalValues[field.key]
        if (cell?.f || cell?.t === 4) parseValue(cell, field, lookup)
        if (String(cell?.v ?? '') === String(displayValue(original, field, lookup))) return
        if (item.status !== 'pending') throw new Error('Only pending proposal rows can be edited.')
        patch[field.key] = parseValue(cell, field, lookup)
      })
      if (Object.keys(patch).length)
        patches.push({
          itemId: id,
          patch: item.action_type === 'revise_transaction' ? { patch } : patch,
        })
    }
    if (remaining.size) throw new Error('Restore deleted proposal rows before confirming.')
  }
  return patches
}
