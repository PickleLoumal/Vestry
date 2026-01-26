import { cn } from '../../lib/utils'

export type TransactionType = 'expense' | 'income' | 'transfer'

interface TransactionTypeSelectorProps {
  value: TransactionType
  onChange: (type: TransactionType) => void
  disabled?: boolean
}

export function TransactionTypeSelector({ 
  value, 
  onChange, 
  disabled = false 
}: TransactionTypeSelectorProps) {
  return (
    <div className="flex gap-12 border-b border-zinc-100 pb-px">
      {(['expense', 'income', 'transfer'] as const).map((type) => {
        const isActive = value === type
        
        return (
          <button
            key={type}
            type="button"
            onClick={() => onChange(type)}
            disabled={disabled}
            className={cn(
              'pb-4 text-xs font-medium uppercase tracking-[0.2em] transition-all duration-500 relative',
              'disabled:opacity-50 disabled:cursor-not-allowed',
              isActive ? 'text-zinc-900' : 'text-zinc-300 hover:text-zinc-500'
            )}
          >
            {type}
            <span className={cn(
              "absolute bottom-0 left-0 w-full h-px bg-zinc-900 transition-transform duration-500 cubic-bezier(0.16, 1, 0.3, 1) origin-left",
              isActive ? "scale-x-100" : "scale-x-0"
            )} />
          </button>
        )
      })}
    </div>
  )
}
