/**
 * Transactions Page
 *
 * A minimalist, typographic-centric journal interface.
 * Split view: Left for entry (focus), Right for history (context).
 */

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import {
  SIDEBAR_LEDGER_PREFILL_STATE_KEY,
  type SidebarLedgerPrefillLocationState,
} from '@/shared/sidebarLedgerPrefill'
import {
  AccountTransactionEditForm,
  QuickAddForm,
  TransactionList,
  type TransactionParseResponse,
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from '../../components/transactions'

export function TransactionsPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const [editingTransaction, setEditingTransaction] = useState<TransactionResponse | null>(null)
  const [prefillFromParse, setPrefillFromParse] = useState<TransactionParseResponse | null>(null)
  const [activeTag, setActiveTag] = useState<string>('all')

  useEffect(() => {
    const state = location.state as SidebarLedgerPrefillLocationState | null
    const parsed = state?.[SIDEBAR_LEDGER_PREFILL_STATE_KEY]
    if (!parsed) return
    setPrefillFromParse(parsed)
    setEditingTransaction(null)
    navigate(
      { pathname: location.pathname, search: location.search, hash: location.hash },
      { replace: true, state: null }
    )
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [location.hash, location.pathname, location.search, location.state, navigate])

  const handleEdit = (transaction: TransactionResponse) => {
    if (isBalanceReconciliationTransaction(transaction)) return
    setEditingTransaction(transaction)
    setPrefillFromParse(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const handleParsed = (parsed: TransactionParseResponse) => {
    setPrefillFromParse(parsed)
    setEditingTransaction(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  return (
    <div className="min-h-screen bg-white text-zinc-900 font-sans text-[16px] font-normal tracking-[-0.01em] selection:bg-zinc-900 selection:text-white pt-[54px] lg:h-screen lg:overflow-hidden lg:flex lg:flex-col">
      <main className="flex w-full flex-1 min-h-0 flex-col lg:flex-row min-h-[calc(100vh-54px)] lg:min-h-0">
        {/* Desktop: two independent scroll regions so wheel over the form does not scroll the list */}
        <aside className="z-10 w-full select-none overflow-y-auto overscroll-y-contain bg-white shadow-[20px_0_40px_-10px_rgba(0,0,0,0.02)] [&_input]:select-text [&_textarea]:select-text lg:h-full lg:min-h-0 lg:w-5/12 lg:shrink-0 xl:w-1/3">
          <QuickAddForm
            prefillFromParse={prefillFromParse}
            selectedTag={activeTag}
            onSuccess={() => {
              setPrefillFromParse(null)
            }}
            onClearPrefill={() => setPrefillFromParse(null)}
            onParsed={handleParsed}
          />
        </aside>

        <div className="flex-1 bg-white px-8 lg:px-16 py-12 lg:py-24 lg:h-full lg:min-h-0 lg:overflow-y-auto overscroll-y-contain">
          <div className="max-w-4xl mx-auto">
            <TransactionList onEdit={handleEdit} activeTag={activeTag} onTagChange={setActiveTag} />
          </div>
        </div>
      </main>

      <Dialog
        open={editingTransaction !== null}
        onOpenChange={(open) => {
          if (!open) setEditingTransaction(null)
        }}
      >
        <DialogContent className="flex max-h-[min(90vh,720px)] flex-col gap-0 overflow-hidden p-0 sm:max-w-4xl">
          {editingTransaction ? (
            <>
              <DialogHeader className="border-b border-border px-6 py-4 text-left">
                <DialogTitle>Edit transaction</DialogTitle>
                <DialogDescription>
                  Update type, amount, description, date, accounts, or category.
                </DialogDescription>
              </DialogHeader>
              <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6">
                <AccountTransactionEditForm
                  key={editingTransaction.id}
                  transaction={editingTransaction}
                  onCancel={() => setEditingTransaction(null)}
                  onSaved={() => setEditingTransaction(null)}
                />
              </div>
            </>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  )
}
