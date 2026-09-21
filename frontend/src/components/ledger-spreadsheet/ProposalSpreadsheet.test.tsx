import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { act, cleanup, render, screen } from '@testing-library/react'
import type { IWorkbookData } from '@univerjs/presets'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ProposalSpreadsheet from './ProposalSpreadsheet'
import { proposalSheets, proposalWorkbook } from './model'
import { flushLedgerEditor } from './pendingEdits'

const mocks = vi.hoisted(() => ({ read: vi.fn(), fetch: vi.fn() }))
vi.mock('@/components/transactions/api', () => ({
  useAccountsForType: () => ({
    isPending: false,
    data: { source_accounts: [], destination_accounts: [] },
  }),
}))
vi.mock('@/shared/api', () => ({
  useListCategoriesCategoriesGet: () => ({ isPending: false, data: { items: [] } }),
}))
vi.mock('@/shared/api/fetcher', () => ({ customFetch: mocks.fetch }))
vi.mock('./LedgerWorkbook', async () => {
  const { useEffect } = await import('react')
  return {
    default: ({ onReady }: { onReady: (handle: unknown) => void }) => {
      useEffect(() => {
        onReady({ read: mocks.read, setEditable: vi.fn() })
        return () => onReady(null)
      }, [onReady])
      return <div>Workbook test boundary</div>
    },
  }
})

function fixture(): ProposalGroupView {
  return {
    group_id: 'save-test',
    kind: 'transaction',
    status: 'pending',
    title: 'Review',
    summary: '',
    version: 1,
    items: ['a', 'b'].map((id, index) => ({
      item_id: id,
      display_order: index,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      current_revision: {
        revision_id: id,
        summary: '',
        details: {},
        impact_snapshot: {},
        status: 'pending',
        payload: { amount: '1', description: id },
      },
    })),
  }
}
let remote: ProposalGroupView
let workbook: IWorkbookData
beforeEach(() => {
  vi.clearAllMocks()
  remote = fixture()
  workbook = proposalWorkbook(remote, proposalSheets(remote), {}) as IWorkbookData
  workbook.sheets.create_transaction.cellData[1][2] = { v: 10 }
  workbook.sheets.create_transaction.cellData[2][2] = { v: 20 }
  mocks.read.mockImplementation(async () => workbook)
  mocks.fetch.mockImplementation(async () => ({ proposal_group: structuredClone(remote) }))
})
afterEach(cleanup)

describe('spreadsheet confirmation handoff', () => {
  it('keeps saved rows after a later failure and retries only remaining edits', async () => {
    let failSecond = true
    const edit = vi.fn(
      async (
        _message: number,
        _group: string,
        id: string,
        version: number,
        patch: Record<string, unknown>
      ) => {
        expect(version).toBe(remote.version)
        if (id === 'b' && failSecond) {
          failSecond = false
          throw new Error('Temporary failure')
        }
        const item = remote.items.find((entry) => entry.item_id === id)!
        item.current_revision = {
          ...item.current_revision,
          revision_id: `${id}-${++remote.version}`,
          payload: { ...item.current_revision.payload, ...patch },
        }
        return structuredClone(remote)
      }
    )
    render(
      <ProposalSpreadsheet
        proposalGroup={fixture()}
        messageId={1}
        canAct
        onEditProposalGroupItem={edit}
        onClose={vi.fn()}
        confirmation={null}
      />
    )
    await act(async () => {
      await expect(flushLedgerEditor('save-test', 1)).rejects.toThrow('Temporary failure')
    })
    expect(screen.getByRole('alert')).toHaveTextContent('Temporary failure')
    expect(remote.items[0].current_revision.payload.amount).toBe('10')
    let version = 0
    await act(async () => {
      version = await flushLedgerEditor('save-test', 1)
    })
    expect(version).toBe(3)
    expect(edit.mock.calls.map((args) => args[2])).toEqual(['a', 'b', 'b'])
    await act(async () => {
      expect(await flushLedgerEditor('save-test', 1)).toBe(3)
    })
    expect(edit).toHaveBeenCalledTimes(3)
  })

  it('does not overwrite a conflicting agent edit', async () => {
    const edit = vi.fn()
    render(
      <ProposalSpreadsheet
        proposalGroup={fixture()}
        messageId={1}
        canAct
        onEditProposalGroupItem={edit}
        onClose={vi.fn()}
        confirmation={null}
      />
    )
    remote.items[0].current_revision.payload.amount = '99'
    await act(async () => {
      await expect(flushLedgerEditor('save-test', 1)).rejects.toThrow('changed in Chat')
    })
    expect(edit).not.toHaveBeenCalled()
  })

  it('blocks saving and confirmation when a formula is unresolved', async () => {
    workbook.sheets.create_transaction.cellData[1][2] = { f: '=1/0', v: '#DIV/0!', t: 4 }
    const edit = vi.fn()
    render(
      <ProposalSpreadsheet
        proposalGroup={fixture()}
        messageId={1}
        canAct
        onEditProposalGroupItem={edit}
        onClose={vi.fn()}
        confirmation={null}
      />
    )
    await act(async () => {
      await expect(flushLedgerEditor('save-test', 1)).rejects.toThrow('formula')
    })
    expect(mocks.fetch).not.toHaveBeenCalled()
    expect(edit).not.toHaveBeenCalled()
  })
})
