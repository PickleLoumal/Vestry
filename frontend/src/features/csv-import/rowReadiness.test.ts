import { describe, expect, it } from 'vitest'
import { checklistItemDone, includeBlockers, rowReadinessSummary } from './rowReadiness'
import type { CsvImportRow, CsvImportRowReadiness } from './types'

function makeRow(readiness?: CsvImportRowReadiness): CsvImportRow {
  return {
    id: 'row-1',
    row_number: 1,
    date: '2026-07-01',
    description: '转账备注：微信转账',
    amount: '50',
    currency: 'CNY',
    account: { id: 'acct-1', name: '零钱' },
    transaction_type: 'income',
    decision: 'include',
    duplicate_status: 'none',
    confidence: 1,
    issues: [],
    issue_details: [],
    readiness,
  }
}

describe('rowReadiness rendering helpers', () => {
  it('summarizes the server checklist without local judgment', () => {
    const summary = rowReadinessSummary(
      makeRow({
        complete: false,
        blockers: [],
        checklist: [
          { id: 'date', label: 'Date', done: true },
          { id: 'amount', label: 'Amount', done: true },
          { id: 'category', label: 'Category', done: false },
        ],
      })
    )
    expect(summary.done).toBe(2)
    expect(summary.total).toBe(3)
    expect(summary.complete).toBe(false)
    expect(summary.items.find((item) => item.id === 'category')).toEqual({
      id: 'category',
      label: 'Category',
      done: false,
    })
  })

  it('maps server blockers to Include gate labels', () => {
    const row = makeRow({
      complete: false,
      blockers: [
        { code: 'unresolved_account', label: 'resolved account' },
        { code: 'invalid_transaction_type', label: 'valid transaction type' },
      ],
      checklist: [],
    })
    expect(includeBlockers(row)).toEqual(['resolved account', 'valid transaction type'])
  })

  it('reports checklist item resolution from the server structure', () => {
    const row = makeRow({
      complete: true,
      blockers: [],
      checklist: [{ id: 'account', label: 'Account', done: true }],
    })
    expect(checklistItemDone(row, 'account')).toBe(true)
    expect(checklistItemDone(row, 'destination')).toBe(false)
  })

  it('degrades to an empty checklist when readiness is missing', () => {
    const summary = rowReadinessSummary(makeRow(undefined))
    expect(summary.total).toBe(0)
    expect(summary.complete).toBe(false)
    expect(includeBlockers(makeRow(undefined))).toEqual([])
  })
})
