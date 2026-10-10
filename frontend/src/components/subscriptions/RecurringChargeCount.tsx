import { cn } from '@/lib/utils'
import { RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export function RecurringChargeCount({
  count,
  label,
  variant = 'inline',
}: {
  count: number
  label: string
  variant?: 'inline' | 'badge'
}) {
  return (
    <span
      className={cn(
        'inline-flex shrink-0 items-center gap-1 font-normal',
        variant === 'badge'
          ? 'vestry-type-small rounded-md bg-emerald-soft px-2 py-0.5 text-emerald-ink'
          : 'text-[11px] tabular-nums text-emerald-ink'
      )}
      aria-label={label}
    >
      <HugeiconsIcon icon={RepeatIcon} size={12} strokeWidth={1.8} aria-hidden />
      <span className={variant === 'badge' ? 'normal-nums' : undefined}>{count}</span>
    </span>
  )
}
