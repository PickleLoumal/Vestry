/**
 * Transactions Page
 *
 * A minimalist, typographic-centric journal interface.
 * Overview-aligned transaction history.
 */

import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useCategories } from '@/features/categories/hooks'
import { FloatingChatInputDock } from '@/pages/ChatPage/FloatingChatInputDock'
import { Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import {
  AccountTransactionEditForm,
  TransactionList,
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from '../../components/transactions'

export function TransactionsPage() {
  const [editingTransaction, setEditingTransaction] = useState<TransactionResponse | null>(null)
  const [activeTag, setActiveTag] = useState<string>('all')
  const [searchParams, setSearchParams] = useSearchParams()
  const categoriesQuery = useCategories()
  const categoryFilter = useMemo(() => {
    const raw = searchParams.get('category')?.trim()
    return raw || null
  }, [searchParams])
  const filteredCategory = useMemo(
    () => categoriesQuery.data?.items.find((category) => category.id === categoryFilter) ?? null,
    [categoriesQuery.data?.items, categoryFilter]
  )
  const categoryLabel =
    filteredCategory?.full_path ||
    filteredCategory?.name ||
    (categoriesQuery.isLoading ? 'Loading category…' : 'Unknown category')

  const clearCategoryFilter = () => {
    const next = new URLSearchParams(searchParams)
    next.delete('category')
    setSearchParams(next, { replace: true })
  }

  const handleEdit = (transaction: TransactionResponse) => {
    if (isBalanceReconciliationTransaction(transaction)) return
    setEditingTransaction(transaction)
  }

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-[16px] font-normal tracking-[-0.01em] text-zinc-900 selection:bg-zinc-900 selection:text-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Transactions' }]} />

      <div className="scrollbar-hide min-h-0 flex-1 overflow-y-auto xl:overflow-hidden">
        <main
          className="mx-auto min-h-full w-full max-w-4xl p-3 select-none xl:h-full xl:min-h-0 [&_input]:select-text [&_textarea]:select-text"
          aria-label="Transactions"
        >
          <section className="relative flex min-h-[calc(100vh-7rem)] w-full max-w-4xl flex-col overflow-visible xl:h-full xl:min-h-0">
            {categoryFilter ? (
              <aside
                aria-label={`Filtered by category: ${categoryLabel}`}
                data-category-filter-bar
                className="mb-3 flex h-10 items-center gap-2 rounded-full bg-white pr-1 pl-3 shadow-[0_0_0_1px_rgba(0,0,0,0.07),0_1px_2px_-1px_rgba(0,0,0,0.05)]"
              >
                <div
                  data-category-filter-value
                  className="flex min-w-0 flex-1 items-center gap-2.5"
                >
                  <CategoryTreeMarker
                    color={filteredCategory?.color || '#A1A1AA'}
                    group={filteredCategory ? !filteredCategory.is_leaf : false}
                  />
                  <span className="truncate text-[13px] font-medium leading-5 text-zinc-800">
                    {categoryLabel}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={clearCategoryFilter}
                  aria-label="Clear category filter"
                  title="Clear category filter"
                  className="flex size-10 shrink-0 items-center justify-center rounded-full text-zinc-500 transition-[background-color,color,scale] duration-150 ease-out hover:bg-zinc-100/70 hover:text-zinc-900 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/40"
                >
                  <HugeiconsIcon icon={Cancel01Icon} size={14} strokeWidth={1.8} aria-hidden />
                </button>
              </aside>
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
        </main>
      </div>

      <Dialog
        open={editingTransaction !== null}
        onOpenChange={(open) => {
          if (!open) setEditingTransaction(null)
        }}
      >
        <DialogContent className="flex max-h-[min(90vh,720px)] flex-col gap-0 overflow-hidden p-0 sm:max-w-[680px]">
          {editingTransaction ? (
            <>
              <DialogHeader className="border-b border-zinc-100 px-6 py-4 text-left">
                <DialogTitle className="text-[16px] font-medium tracking-[-0.02em]">
                  Edit transaction
                </DialogTitle>
                <DialogDescription className="sr-only">
                  Update type, amount, description, date, accounts, or category.
                </DialogDescription>
              </DialogHeader>
              <div className="min-h-0 flex-1">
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
