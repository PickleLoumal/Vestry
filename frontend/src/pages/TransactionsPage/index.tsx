/**
 * Transactions Page
 * 
 * A minimalist, typographic-centric journal interface.
 * Split view: Left for entry (focus), Right for history (context).
 */

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { QuickAddForm, TransactionList, type TransactionResponse } from '../../components/transactions'

export function TransactionsPage() {
  const [editingTransaction, setEditingTransaction] = useState<TransactionResponse | null>(null)

  const handleEdit = (transaction: TransactionResponse) => {
    setEditingTransaction(transaction)
    // Future: Scroll to form and populate
    console.log('Edit transaction:', transaction)
  }

  return (
    <div className="min-h-screen bg-white text-zinc-900 font-sans selection:bg-zinc-900 selection:text-white">
      
      {/* Navigation - Floating, Minimal */}
      <nav className="fixed top-8 left-8 z-50 mix-blend-difference text-white">
        <Link to="/" className="text-xl font-bold tracking-tighter hover:opacity-70 transition-opacity">
          Vestry.
        </Link>
      </nav>

      <nav className="fixed top-8 right-8 z-50 flex gap-8 text-xs font-mono uppercase tracking-widest mix-blend-difference text-white">
        <Link to="/quant" className="hover:opacity-70 transition-opacity">Analysis</Link>
        <Link to="/chat" className="hover:opacity-70 transition-opacity">Chat</Link>
      </nav>

      {/* Main Layout - Split Screen */}
      <main className="flex flex-col lg:flex-row min-h-screen">
        
        {/* Left: The Entry (Focus) - Sticky */}
        <aside className="w-full lg:w-5/12 xl:w-1/3 bg-white z-10 shadow-[20px_0_40px_-10px_rgba(0,0,0,0.02)] lg:h-screen lg:sticky lg:top-0 overflow-y-auto no-scrollbar">
          <QuickAddForm onSuccess={() => {
            // Optional: Trigger list refresh or show toast
          }} />
        </aside>

        {/* Right: The Ledger (Context) */}
        <div className="flex-1 bg-[#FAFAFA] px-8 lg:px-16 py-12 lg:py-24">
          <div className="max-w-4xl mx-auto">
            <TransactionList onEdit={handleEdit} />
          </div>
        </div>

      </main>
    </div>
  )
}
