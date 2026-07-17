import { describe, expect, it } from 'vitest'
import { rowReadinessSummary } from './rowReadiness'
import type { CsvImportRow } from './types'

function makeRow(overrides: Partial<CsvImportRow> = {}): CsvImportRow {
  return {
    id: 'row-1',
    row_number: 1,
    date: '2026-07-01',
    description: '转账备注：微信转账',
    amount: 50,
    currency: 'CNY',
    account: { id: 'acct-1', name: '零钱' },
    transaction_type: 'income',
    decision: 'include',
    duplicate_status: 'none',
    confidence: 1,
    issues: [],
    ...overrides,
  }
}

describe('rowReadinessChecklist', () => {
  it('treats missing category as incomplete for non-transfer WeChat-style rows', () => {
    const summary = rowReadinessSummary(makeRow({ category: null }), [])
    expect(summary.complete).toBe(false)
    expect(summary.items.find((item) => item.id === 'category')).toEqual({
      id: 'category',
      label: 'Category',
      done: false,
    })
    expect(summary.done).toBe(summary.total - 1)
  })

  it('marks category complete once a leaf is present', () => {
    const summary = rowReadinessSummary(
      makeRow({
        category: { id: 'cat-1', name: 'Refunds', path: ['Income', 'Refunds'] },
      }),
      []
    )
    expect(summary.items.find((item) => item.id === 'category')?.done).toBe(true)
    expect(summary.complete).toBe(true)
  })

  it('does not require category for transfers', () => {
    const summary = rowReadinessSummary(
      makeRow({
        transaction_type: 'transfer',
        category: null,
        counter_account: { id: 'acct-2', name: 'Bank' },
      }),
      []
    )
    expect(summary.items.some((item) => item.id === 'category')).toBe(false)
    expect(summary.complete).toBe(true)
  })
})
