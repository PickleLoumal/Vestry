import { cn } from '../../lib/utils'

export type TransactionType = 'expense' | 'income' | 'transfer'

interface TransactionTypeSelectorProps {
  value: TransactionType
  onChange: (type: TransactionType) => void
  disabled?: boolean
  darkMode?: boolean
}

export function TransactionTypeSelector({
  value,
  onChange,
  disabled = false,
  darkMode = false,
}: TransactionTypeSelectorProps) {
  return (
    <div
      className={cn(
        'flex gap-12 border-b pb-px transition-colors duration-300',
        darkMode ? 'border-zinc-800' : 'border-zinc-100'
      )}
    >
      {(['expense', 'income', 'transfer'] as const).map((type) => {
        const isActive = value === type

        return (
          <button
            key={type}
            type="button"
            onClick={() => onChange(type)}
            disabled={disabled}
            className={cn(
              'pb-4 text-sm font-medium transition-all duration-500 relative capitalize',
              'disabled:opacity-50 disabled:cursor-not-allowed',
              isActive
                ? darkMode
                  ? 'text-white'
                  : 'text-zinc-900'
                : darkMode
                  ? 'text-zinc-600 hover:text-zinc-400'
                  : 'text-zinc-300 hover:text-zinc-500'
            )}
          >
            {type}
            <span
              className={cn(
                'absolute bottom-0 left-0 w-full h-px transition-transform duration-500 cubic-bezier(0.16, 1, 0.3, 1) origin-left',
                isActive ? 'scale-x-100' : 'scale-x-0',
                darkMode ? 'bg-white' : 'bg-zinc-900'
              )}
            />
          </button>
        )
      })}
    </div>
  )
}
