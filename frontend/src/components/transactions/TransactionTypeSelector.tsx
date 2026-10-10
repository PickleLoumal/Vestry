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
  disabled = false,
}: TransactionTypeSelectorProps) {
  return (
    <div
      className={cn(
        'flex gap-12 border-b pb-px transition-colors duration-300',
        'border-border-soft'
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
              isActive ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'
            )}
          >
            {type}
            <span
              className={cn(
                'absolute bottom-0 left-0 w-full h-px transition-transform duration-500 cubic-bezier(0.16, 1, 0.3, 1) origin-left',
                isActive ? 'scale-x-100' : 'scale-x-0',
                'bg-foreground'
              )}
            />
          </button>
        )
      })}
    </div>
  )
}
