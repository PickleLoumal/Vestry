import { proposalCsv } from '@/pages/ChatPage/chatWorkspaceFiles'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import type { IWorkbookData } from '@univerjs/presets'
import { describe, expect, it } from 'vitest'
import { proposalSheets, proposalWorkbook, workbookPatches } from './model'

const group: ProposalGroupView = {
  group_id: 'spreadsheet-demo',
  kind: 'transaction',
  status: 'pending',
  title: 'Ledger draft',
  summary: '',
  version: 1,
  items: ['a', 'b'].map((id, index) => ({
    item_id: id,
    display_order: index,
    action_type: 'create_transaction',
    status: 'pending',
    execution_result: null,
    current_revision: {
      revision_id: `revision-${id}`,
      summary: '',
      status: 'pending',
      details: {},
      impact_snapshot: {},
      payload: {
        description: `Sample ${id}`,
        amount: index ? '9007199254740993.01' : '10.25',
        currency: 'HKD',
        type: 'expense',
        category_id: 'food',
        date: '2026-09-14',
        tags: [],
      },
    },
  })),
}
const lookup = {
  category_id: [
    { id: 'food', label: 'Living / Food' },
    { id: 'travel', label: 'Travel / Food' },
  ],
}
function setup() {
  const sheets = proposalSheets([structuredClone(group)])
  const workbook = proposalWorkbook(group, sheets, lookup) as IWorkbookData
  return { sheets, workbook, data: workbook.sheets.create_transaction.cellData }
}

describe('ledger workbook adapter', () => {
  it('round-trips unchanged values without rounding decimal strings', () => {
    const { sheets, workbook, data } = setup()
    expect(data[2][2]?.v).toBe('9007199254740993.01')
    expect(workbookPatches(workbook, sheets, lookup)).toEqual([])
  })
  it('retains proposal identity after sorting and resolves category dropdown IDs', () => {
    const { sheets, workbook, data } = setup()
    ;[data[1], data[2]] = [data[2], data[1]]
    data[1][9] = { v: 'Travel / Food' }
    expect(workbookPatches(workbook, sheets, lookup)).toEqual([
      { itemId: 'b', patch: { category_id: 'travel' } },
    ])
  })
  it('writes calculated values, never formula text, and rejects formula errors', () => {
    const { sheets, workbook, data } = setup()
    data[1][2] = { f: '=SUM(10,20)', v: 30, t: 2 }
    expect(workbookPatches(workbook, sheets, lookup)).toEqual([
      { itemId: 'a', patch: { amount: '30' } },
    ])
    data[1][2] = { f: '=1/0', v: '#DIV/0!', t: 4 }
    expect(() => workbookPatches(workbook, sheets, lookup)).toThrow('formula')
  })
  it('refuses missing or duplicated row identities instead of writing another transaction', () => {
    const { sheets, workbook, data } = setup()
    data[2] = data[1]
    expect(() => workbookPatches(workbook, sheets, lookup)).toThrow('duplicate')
  })
  it('rejects malformed monetary input and unknown category choices', () => {
    const { sheets, workbook, data } = setup()
    data[1][2] = { v: '12oops' }
    expect(() => workbookPatches(workbook, sheets, lookup)).toThrow('valid number')
    data[1][2] = { v: '10.25' }
    data[1][9] = { v: 'Food' }
    expect(() => workbookPatches(workbook, sheets, lookup)).toThrow('dropdown')
  })
})

it('edits a transaction revision from its resulting snapshot without replacing its identity', () => {
  const revisionGroup = structuredClone(group)
  revisionGroup.kind = 'transaction_change'
  revisionGroup.items = [revisionGroup.items[0]]
  const item = revisionGroup.items[0]
  item.action_type = 'revise_transaction'
  item.current_revision.details = { after: { ...item.current_revision.payload, amount: '120.00' } }
  item.current_revision.payload = {
    transaction_id: 'tx',
    expected_journal_entry_id: 'journal',
    patch: { amount: '120.00' },
  }
  const sheets = proposalSheets([revisionGroup])
  const workbook = proposalWorkbook(revisionGroup, sheets, lookup) as IWorkbookData
  const data = workbook.sheets.revise_transaction.cellData
  expect(data[1][2]?.v).toBe(120)
  expect(proposalCsv([revisionGroup])).toContain('120.00')
  expect(proposalCsv([revisionGroup])).toContain('Sample a')
  expect(workbookPatches(workbook, sheets, lookup)).toEqual([])
  data[1][2] = { v: '150.25' }
  data[1][9] = { v: '' }
  expect(workbookPatches(workbook, sheets, lookup)).toEqual([
    { itemId: 'a', patch: { patch: { amount: '150.25', category_id: null } } },
  ])
  item.status = 'approved'
  expect(() => workbookPatches(workbook, sheets, lookup)).toThrow('Only pending')
})
