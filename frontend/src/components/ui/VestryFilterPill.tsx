import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'
import { Button, type ButtonProps } from './Button'

export interface VestryFilterPillProps extends Omit<ButtonProps, 'children' | 'size' | 'variant'> {
  label: ReactNode
  count: number
  selected: boolean
  icon?: ReactNode
}

/** Canonical count-bearing filter control used across Vestry workspaces. */
export function VestryFilterPill({
  label,
  count,
  selected,
  icon,
  className,
  'aria-label': ariaLabel,
  ...props
}: VestryFilterPillProps) {
  const formattedCount = count.toLocaleString()

  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      aria-pressed={selected}
      aria-label={ariaLabel ?? `${String(label)} ${formattedCount}`}
      className={cn(
        'vestry-filter-pill h-7 gap-1.5 rounded-full border-[0.5px] border-black/[0.08] px-3 text-[12px] shadow-none',
        selected
          ? 'bg-muted text-foreground hover:bg-muted dark:border-border-strong dark:bg-accent dark:hover:bg-accent'
          : 'bg-background text-strong hover:bg-surface-soft dark:border-border dark:bg-background dark:hover:bg-surface-soft',
        className
      )}
      {...props}
    >
      {icon}
      <span>{label}</span>
      <span className="text-[11px] text-muted-foreground">{formattedCount}</span>
    </Button>
  )
}
