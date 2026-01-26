import { cn } from '../../lib/utils'

export type Period = 'this_month' | 'last_month' | 'this_year' | 'all' | 'custom'

interface PeriodSelectorProps {
  value: Period
  onChange: (period: Period) => void
  className?: string
}

export function PeriodSelector({ value, onChange, className }: PeriodSelectorProps) {
  const periods: { value: Period; label: string }[] = [
    { value: 'this_month', label: 'This Month' },
    { value: 'last_month', label: 'Last Month' },
    { value: 'this_year', label: 'This Year' },
    { value: 'all', label: 'All Time' },
    { value: 'custom', label: 'Custom' },
  ]

  return (
    <div className={cn("flex gap-8", className)}>
      {periods.map((period) => (
        <button
          key={period.value}
          onClick={() => onChange(period.value)}
          className={cn(
            "text-[10px] uppercase tracking-[0.2em] transition-all duration-300 relative pb-2",
            value === period.value 
              ? "text-zinc-900 font-medium" 
              : "text-zinc-400 hover:text-zinc-600"
          )}
        >
          {period.label}
          <span className={cn(
            "absolute bottom-0 left-0 w-full h-px bg-zinc-900 transition-transform duration-300 origin-left",
            value === period.value ? "scale-x-100" : "scale-x-0"
          )} />
        </button>
      ))}
    </div>
  )
}
