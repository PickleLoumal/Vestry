/**
 * Transactions Page
 * 
 * A minimalist, typographic-centric journal interface.
 * Split view: Left for entry (focus), Right for history (context).
 */

import { useState } from 'react'
import { QuickAddForm, TransactionList, type TransactionResponse } from '../../components/transactions'

export function TransactionsPage() {
  const [editingTransaction, setEditingTransaction] = useState<TransactionResponse | null>(null)

  const handleEdit = (transaction: TransactionResponse) => {
    setEditingTransaction(transaction)
    // Scroll to form
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const handleCancelEdit = () => {
    setEditingTransaction(null)
  }

  return (
    <div className="min-h-screen bg-white text-zinc-900 font-sans text-[16px] font-normal tracking-[-0.01em] selection:bg-zinc-900 selection:text-white pt-[54px]">
      
      {/* Main Layout - Split Screen */}
      <main className="flex flex-col lg:flex-row min-h-[calc(100vh-54px)]">
        
        {/* Left: The Entry (Focus) - Fixed height, no scroll */}
        <aside className="w-full lg:w-5/12 xl:w-1/3 bg-white z-10 shadow-[20px_0_40px_-10px_rgba(0,0,0,0.02)] lg:h-[calc(100vh-54px)] lg:sticky lg:top-[54px] overflow-hidden">
          <QuickAddForm 
            editingTransaction={editingTransaction}
            onCancelEdit={handleCancelEdit}
            onSuccess={() => {
              setEditingTransaction(null)
            }} 
          />
        </aside>

        {/* Right: The Ledger (Context) */}
        <div className="flex-1 bg-white px-8 lg:px-16 py-12 lg:py-24">
          <div className="max-w-4xl mx-auto">
            <TransactionList onEdit={handleEdit} />
          </div>
        </div>

      </main>
    </div>
  )
}
