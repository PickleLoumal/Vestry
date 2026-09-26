import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import type { Meta, StoryObj } from '@storybook/react-vite'
import { StrictMode, useMemo, useRef, useState } from 'react'
import LedgerWorkbook, { type LedgerWorkbookHandle } from './LedgerWorkbook'
import { proposalSheets, proposalWorkbook, workbookPatches } from './model'

const sample: ProposalGroupView = {
  group_id: 'univer-demo',
  kind: 'transaction',
  status: 'pending',
  title: 'Ledger draft',
  summary: '',
  version: 1,
  items: ['Lunch', 'Coffee'].map((description, index) => ({
    item_id: `sample-${index}`,
    display_order: index,
    action_type: 'create_transaction',
    status: 'pending',
    execution_result: null,
    current_revision: {
      revision_id: `revision-${index}`,
      status: 'pending',
      summary: '',
      details: {},
      impact_snapshot: {},
      payload: {
        description,
        amount: index ? '24' : '60',
        currency: 'HKD',
        date: '2026-09-14',
        type: 'expense',
        category_id: 'food',
        source_account_id: 'cash',
        tags: [],
      },
    },
  })),
}
const lookup = {
  source_account_id: [
    { id: 'cash', label: 'Cash · HKD' },
    { id: 'bank', label: 'Bank · HKD' },
  ],
  category_id: [
    { id: 'food', label: 'Living / Food' },
    { id: 'transport', label: 'Living / Transport' },
  ],
}
function Demo() {
  const [visible, setVisible] = useState(true)
  const handle = useRef<LedgerWorkbookHandle | null>(null)
  const [result, setResult] = useState('Edit cells, try =SUM(10,20), then read the draft.')
  const sheets = useMemo(() => proposalSheets([sample]), [])
  return (
    <div className="flex h-screen flex-col bg-zinc-50 p-4">
      <h1 className="mb-3 text-sm font-medium tracking-tight">Ledger draft · sample data</h1>
      <VestryCard className="min-h-0 flex-1">
        {visible && (
          <StrictMode>
            <LedgerWorkbook
              initialData={proposalWorkbook(sample, sheets, lookup)}
              sheets={sheets}
              lookup={lookup}
              editable
              onReady={(value) => {
                handle.current = value
              }}
            />
          </StrictMode>
        )}
      </VestryCard>
      <div className="mt-3 flex items-center gap-2">
        <Button
          type="button"
          size="sm"
          onClick={async () => {
            try {
              if (handle.current)
                setResult(
                  JSON.stringify(workbookPatches(await handle.current.read(), sheets, lookup))
                )
            } catch (error) {
              setResult(String(error))
            }
          }}
        >
          Read draft
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={() => setVisible((value) => !value)}
        >
          {visible ? 'Hide workbook' : 'Show workbook'}
        </Button>
      </div>
      <output className="mt-2 text-xs text-muted-foreground">{result}</output>
    </div>
  )
}
export default {
  title: 'Ledger/Spreadsheet',
  component: Demo,
  parameters: { layout: 'fullscreen' },
} satisfies Meta<typeof Demo>
export const Editable: StoryObj<typeof Demo> = {}
