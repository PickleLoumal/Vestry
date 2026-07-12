/**
 * Transactions Page
 *
 * A minimalist, typographic-centric journal interface.
 * Overview-aligned split view with history and quick entry.
 */

import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { FloatingChatInputDock } from '@/pages/ChatPage/FloatingChatInputDock'
import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import {
  AccountTransactionEditForm,
  QuickAddForm,
  TransactionList,
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from '../../components/transactions'

export function TransactionsPage() {
  const [editingTransaction, setEditingTransaction] = useState<TransactionResponse | null>(null)
  const [activeTag, setActiveTag] = useState<string>('all')
  const [searchParams] = useSearchParams()
  const categoryFilter = useMemo(() => {
    const raw = searchParams.get('category')?.trim()
    return raw || null
  }, [searchParams])

  const handleEdit = (transaction: TransactionResponse) => {
    if (isBalanceReconciliationTransaction(transaction)) return
    setEditingTransaction(transaction)
  }

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-[16px] font-normal tracking-[-0.01em] text-zinc-900 selection:bg-zinc-900 selection:text-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Transactions' }]} />

      <div className="scrollbar-hide min-h-0 flex-1 overflow-y-auto xl:overflow-hidden">
        <main
          className="mx-auto grid min-h-full w-full max-w-[82rem] grid-cols-1 gap-4 p-3 select-none xl:h-full xl:min-h-0 xl:grid-cols-[minmax(0,56rem)_minmax(0,25rem)] [&_input]:select-text [&_textarea]:select-text"
          aria-label="Transactions"
        >
          <section className="relative flex min-h-[calc(100vh-7rem)] w-full max-w-4xl flex-col overflow-visible xl:min-h-0">
            {categoryFilter ? (
              <div className="mb-2 rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 text-[12px] text-zinc-600">
                Filtered by category
              </div>
            ) : null}
            <div className="scrollbar-hide -mx-2 min-h-0 flex-1 overflow-visible px-2 xl:overflow-y-auto xl:pr-3">
              <div className="-mt-2 flex flex-col pb-40 pt-2">
                <TransactionList
                  onEdit={handleEdit}
                  activeTag={activeTag}
                  onTagChange={setActiveTag}
                  categoryId={categoryFilter}
                />
              </div>
            </div>

            <FloatingChatInputDock />
          </section>

          <aside className="scrollbar-hide -mx-2 -mt-3 min-w-0 px-2 pt-3 xl:min-h-0 xl:overflow-y-auto">
            <QuickAddForm
              className="justify-start px-4 py-4 lg:px-4 lg:py-4"
              selectedTag={activeTag}
            />
          </aside>
        </main>
      </div>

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
