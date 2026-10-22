import { cn } from '@/lib/utils'
import { ChevronDown } from '@/components/icons/AppIcons'
import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from 'react'

export type VestrySelectionPillSize = 'default' | 'compact'

export interface VestrySelectionPillProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> {
  label: ReactNode
  meta?: ReactNode
  open?: boolean
  size?: VestrySelectionPillSize
}

/** Canonical trigger for compact selection menus across Vestry. */
export const VestrySelectionPill = forwardRef<HTMLButtonElement, VestrySelectionPillProps>(
  ({ label, meta, open = false, size = 'default', className, type = 'button', ...props }, ref) => (
    <button
      ref={ref}
      type={type}
      aria-expanded={open}
      className={cn(
        'vestry-selection-pill group inline-flex h-7 max-w-full items-center rounded-full text-[13px]',
        'tracking-[-0.01em] text-strong select-none',
        'transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
        'disabled:pointer-events-none disabled:opacity-40',
        size === 'compact' ? 'gap-1 px-2 font-normal' : 'gap-1.5 px-2.5 font-medium',
        open && 'bg-muted',
        className
      )}
      {...props}
    >
      <span className="min-w-0 truncate text-secondary-text">{label}</span>
      {meta != null && meta !== '' ? (
        <span className="shrink-0 font-normal text-subtle">{meta}</span>
      ) : null}
      <ChevronDown
        size={13}
        strokeWidth={1.5}
        className={cn(
          'shrink-0 text-secondary-text opacity-50 transition-opacity transition-transform duration-150 group-hover:opacity-100',
          size === 'compact' && 'size-3',
          open && 'rotate-180 opacity-100'
        )}
        aria-hidden
      />
    </button>
  )
)

VestrySelectionPill.displayName = 'VestrySelectionPill'
