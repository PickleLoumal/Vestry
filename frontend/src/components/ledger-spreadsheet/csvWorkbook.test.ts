import { describe, expect, it } from 'vitest'
import { csvWorkbook, decodeCsv } from './csvWorkbook'

describe('CSV source preview', () => {
  it('preserves quoted commas, newlines, escaped quotes, blank and uneven rows', () => {
    const { workbook, rowCount, columnCount } = csvWorkbook(
      'Statement\r\n\r\nname,note,id,\r\n"A,B","line 1\n""line 2""",0000123,\r\n',
      'file',
      'statement.csv'
    )
    const cells = workbook.sheets!.csv.cellData!
    expect(rowCount).toBe(4)
    expect(columnCount).toBe(4)
    expect(cells[0][0].v).toBe('Statement')
    expect(cells[1][0].v).toBe('')
    expect(cells[3][0].v).toBe('A,B')
    expect(cells[3][1].v).toBe('line 1\n"line 2"')
    expect(cells[3][2].v).toBe('0000123')
    expect(cells[3][3].v).toBe('')
  })

  it('keeps long identifiers and formula-looking source values as text', () => {
    const { workbook } = csvWorkbook('12345678901234567890,=1+2,+42,-001\n', 'id', 'raw.csv')
    expect(Object.values(workbook.sheets!.csv.cellData![0])).toEqual([
      { v: '12345678901234567890', t: 1 },
      { v: '=1+2', t: 1 },
      { v: '+42', t: 1 },
      { v: '-001', t: 1 },
    ])
  })

  it('includes the entire file without a preview row cutoff', () => {
    const text = Array.from({ length: 3000 }, (_, i) => `row-${i},${i}`).join('\n')
    const { workbook, rowCount } = csvWorkbook(text, 'id', 'large.csv')
    expect(rowCount).toBe(3000)
    expect(workbook.sheets!.csv.cellData![2999][0].v).toBe('row-2999')
  })

  it('decodes UTF-8 BOM and GBK Chinese without corrupting source text', () => {
    expect(decodeCsv(new TextEncoder().encode('\ufeff中文,1\r\n'))).toBe('中文,1\r\n')
    expect(decodeCsv(new Uint8Array([0xd6, 0xd0, 0xce, 0xc4, 44, 49]))).toBe('中文,1')
  })

  it.each([
    [0xff, 0xfe, 0x2d, 0x4e, 44, 0, 49, 0],
    [0xfe, 0xff, 0x4e, 0x2d, 0, 44, 0, 49],
  ])('decodes UTF-16 CSV with a byte-order mark: %j', (...bytes) => {
    expect(decodeCsv(new Uint8Array(bytes))).toBe('中,1')
  })
})
