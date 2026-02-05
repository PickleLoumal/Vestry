import { useState } from 'react'
import { Pencil, Trash2 } from 'lucide-react'
import { cn, formatCurrency } from '../../lib/utils'
import { useDeleteTransaction } from './api'
import type { TransactionResponse } from './types'

interface TransactionCardProps {
  transaction: TransactionResponse
  onEdit?: (transaction: TransactionResponse) => void
  className?: string
}

export function TransactionCard({ transaction, onEdit, className }: TransactionCardProps) {
  const [isHovered, setIsHovered] = useState(false)
  const deleteTransaction = useDeleteTransaction()

  const type = transaction.type as 'expense' | 'income' | 'transfer'

  const handleDelete = async () => {
    if (!confirm('Delete this transaction?')) return
    
    try {
      await deleteTransaction.mutateAsync(transaction.id)
    } catch (error) {
      console.error('Failed to delete transaction:', error)
    }
  }

  // Format amount with sign
  const displayAmount = type === 'expense' 
    ? `-${formatCurrency(transaction.amount, transaction.currency)}`
    : type === 'income'
    ? `+${formatCurrency(transaction.amount, transaction.currency)}`
    : formatCurrency(transaction.amount, transaction.currency)

  // Color logic - purely typographic
  const amountColor = type === 'income' ? 'text-emerald-600' : 'text-zinc-900'

  return (
    <div
      className={cn(
        'group relative py-5 px-4 -mx-4 rounded-xl transition-all duration-300 cursor-default overflow-hidden',
        'hover:bg-white hover:shadow-[0_2px_20px_-4px_rgba(0,0,0,0.05)]',
        className
      )}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      onClick={() => onEdit?.(transaction)}
    >
      <div className="flex items-baseline justify-between gap-12">
        
        {/* Left: Description & Meta */}
        <div className="flex-1 min-w-0">
          <div className="flex items-baseline gap-4">
            <span className="text-base font-light text-zinc-900 truncate tracking-tight group-hover:text-black transition-colors">
              {transaction.description}
            </span>
            {transaction.category && (
              <span className="text-[10px] font-medium text-zinc-400 uppercase tracking-widest opacity-60 group-hover:opacity-100 transition-opacity">
                {transaction.category}
              </span>
            )}
          </div>
          
          <div className="mt-1.5 flex items-center gap-3 text-[10px] text-zinc-400 font-mono tracking-wide opacity-60 group-hover:opacity-100 transition-opacity">
            <span>{transaction.source_account}</span>
            <span className="text-zinc-300">→</span>
            <span>{transaction.destination_account}</span>
            
            {transaction.tags && transaction.tags.length > 0 && (
              <>
                <span className="text-zinc-200 mx-1">•</span>
                <span className="flex gap-2">
                  {transaction.tags.map(tag => (
                    <span key={tag} className="text-zinc-500">#{tag}</span>
                  ))}
                </span>
              </>
            )}
          </div>
        </div>

        {/* Right: Amount */}
        <div className={cn(
          'font-light text-lg tracking-tight whitespace-nowrap tabular-nums transition-transform duration-300 group-hover:-translate-x-2',
          amountColor
        )}>
          {displayAmount}
        </div>
      </div>

      {/* Floating Actions - Gradient fade from right */}
      <div className={cn(
        'absolute right-0 top-0 bottom-0 flex items-center gap-3 pr-6 pl-12 transition-all duration-500 z-10',
        'bg-gradient-to-l from-white via-white/95 to-transparent backdrop-blur-sm',
        isHovered ? 'opacity-100 translate-x-0' : 'opacity-0 translate-x-4 pointer-events-none'
      )}>
        <button
          onClick={(e) => {
            e.stopPropagation()
            onEdit?.(transaction)
          }}
          className="p-2 text-zinc-400 hover:text-zinc-900 transition-colors rounded-full hover:bg-zinc-100/50"
          title="Edit transaction"
        >
          <Pencil className="w-4 h-4" />
        </button>
        <button
          onClick={(e) => {
            e.stopPropagation()
            handleDelete()
          }}
          disabled={deleteTransaction.isPending}
          className="p-2 text-zinc-400 hover:text-red-600 transition-colors rounded-full hover:bg-red-50/50"
          title="Delete transaction"
        >
          <Trash2 className="w-4 h-4" />
        </button>
      </div>
    </div>
  )
}
