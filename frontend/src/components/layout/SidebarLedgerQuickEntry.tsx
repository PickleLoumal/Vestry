import { AiParseInput } from '@/components/transactions/AiParseInput'
import type { TransactionParseResponse } from '@/components/transactions/types'
import { SIDEBAR_LEDGER_PREFILL_STATE_KEY } from '@/shared/sidebarLedgerPrefill'
import { useNavigate } from 'react-router-dom'

export function SidebarLedgerQuickEntry() {
  const navigate = useNavigate()

  const goTransactionsWithPrefill = (parsed: TransactionParseResponse) => {
    navigate('/transactions', {
      state: { [SIDEBAR_LEDGER_PREFILL_STATE_KEY]: parsed },
    })
  }

  return (
    <div className="shrink-0 px-4 pb-4 pt-2">
      <AiParseInput
        variant="sidebar"
        selectedTag="all"
        onParsed={goTransactionsWithPrefill}
        onSaveSuccess={() => navigate('/transactions')}
      />
    </div>
  )
}
