/**
 * Transactions Page
 *
 * A minimalist, typographic-centric journal interface.
 * Split view: Left for entry (focus), Right for history (context).
 */

import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useState } from 'react'

import {
  AccountTransactionEditForm,
  QuickAddForm,
  TransactionList,
  type TransactionParseResponse,
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from '../../components/transactions'

export function TransactionsPage() {
  const [editingTransaction, setEditingTransaction] = useState<TransactionResponse | null>(null)
  const [prefillFromParse, setPrefillFromParse] = useState<TransactionParseResponse | null>(null)
  const [activeTag, setActiveTag] = useState<string>('all')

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
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white font-sans text-[16px] font-normal tracking-[-0.01em] text-zinc-900 selection:bg-zinc-900 selection:text-white lg:flex lg:flex-col">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Transactions' }]} />
      <main className="flex min-h-0 w-full flex-1 flex-col lg:min-h-0 lg:flex-row">
        {/* Desktop: two independent scroll regions so wheel over the form does not scroll the list */}
        <aside className="z-10 w-full select-none overflow-y-auto overscroll-y-contain border-b border-zinc-100 bg-white [&_input]:select-text [&_textarea]:select-text lg:h-full lg:min-h-0 lg:w-5/12 lg:shrink-0 lg:border-b-0 lg:border-r xl:w-1/3">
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

        <div className="flex-1 bg-white px-8 py-10 overscroll-y-contain lg:h-full lg:min-h-0 lg:overflow-y-auto lg:px-14 lg:py-14">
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
