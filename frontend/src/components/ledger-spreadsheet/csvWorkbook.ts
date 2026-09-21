import type { ICellData, IWorkbookData } from '@univerjs/presets'
import { csvParseRows } from 'd3-dsv'

export function decodeCsv(bytes: Uint8Array): string {
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder('utf-16le').decode(bytes)
  if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder('utf-16be').decode(bytes)
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    return new TextDecoder('gb18030', { fatal: true }).decode(bytes)
  }
}

export function csvWorkbook(text: string, id: string, name: string) {
  const rows = csvParseRows(text)
  const columnCount = rows.reduce((count, row) => Math.max(count, row.length), 0)
  const cellData: Record<number, Record<number, ICellData>> = {}
  rows.forEach((row, index) => {
    // Preview source text verbatim: IDs keep their zeros and precision, and
    // strings beginning with '=' are not executable spreadsheet formulas.
    cellData[index] = Object.fromEntries(row.map((value, col) => [col, { v: value, t: 1 }]))
  })
  const workbook: Partial<IWorkbookData> = {
    id,
    name,
    sheetOrder: ['csv'],
    sheets: {
      csv: {
        id: 'csv',
        name: 'CSV',
        rowCount: Math.max(100, rows.length),
        columnCount: Math.max(26, columnCount),
        cellData,
        defaultStyle: {
          ff: 'Inter Variable',
          fs: 10,
          cl: { rgb: '#18181b' },
          vt: 2,
          pd: { l: 8, r: 8, t: 2, b: 2 },
        },
        defaultColumnWidth: 180,
        defaultRowHeight: 32,
        rowHeader: { width: 48 },
        columnHeader: { height: 26 },
        gridlinesColor: '#ededf0',
      },
    },
  }
  return { workbook, rowCount: rows.length, columnCount }
}
