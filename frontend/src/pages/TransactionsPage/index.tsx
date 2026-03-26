/**
 * Transactions Page
 *
 * A minimalist, typographic-centric journal interface.
 * Split view: Left for entry (focus), Right for history (context).
 */

import { useState } from 'react'
import {
  QuickAddForm,
  TransactionList,
  type TransactionResponse,
  type TransactionParseResponse,
} from '../../components/transactions'

export function TransactionsPage() {
  const [editingTransaction, setEditingTransaction] =
    useState<TransactionResponse | null>(null)
  const [prefillFromParse, setPrefillFromParse] =
    useState<TransactionParseResponse | null>(null)
  const [activeTag, setActiveTag] = useState<string>('all')

  const handleEdit = (transaction: TransactionResponse) => {
    setEditingTransaction(transaction)
    setPrefillFromParse(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const handleCancelEdit = () => {
    setEditingTransaction(null)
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
        <aside className="w-full lg:w-5/12 xl:w-1/3 bg-white z-10 shadow-[20px_0_40px_-10px_rgba(0,0,0,0.02)] lg:h-full lg:min-h-0 lg:shrink-0 overflow-y-auto overscroll-y-contain">
          <QuickAddForm
            editingTransaction={editingTransaction}
            prefillFromParse={prefillFromParse}
            selectedTag={activeTag}
            onCancelEdit={handleCancelEdit}
            onSuccess={() => {
              setEditingTransaction(null)
              setPrefillFromParse(null)
            }}
            onClearPrefill={() => setPrefillFromParse(null)}
            onParsed={handleParsed}
            onSaveSuccess={() => setEditingTransaction(null)}
          />
        </aside>

        <div className="flex-1 bg-white px-8 lg:px-16 py-12 lg:py-24 lg:h-full lg:min-h-0 lg:overflow-y-auto overscroll-y-contain">
          <div className="max-w-4xl mx-auto">
            <TransactionList
              onEdit={handleEdit}
              activeTag={activeTag}
              onTagChange={setActiveTag}
            />
          </div>
        </div>
      </main>
    </div>
  )
}
