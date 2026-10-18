import { VestryIcon } from '@/components/icons/VestryIcon'
import type { VestryIconName } from '@/components/icons/vestryIconCatalog'
import { cn } from '@/lib/utils'
import { HugeiconsIcon } from '@hugeicons/react'
import { forwardRef, type ButtonHTMLAttributes, type ComponentProps } from 'react'

export type AttributeChipProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'value'> & {
  icon?: ComponentProps<typeof HugeiconsIcon>['icon'] | VestryIconName
  label: string
  previousValue?: string
  value?: string | null
  open: boolean
}

export const AttributeChip = forwardRef<HTMLButtonElement, AttributeChipProps>(
  (
    { icon, label, value, previousValue, open, disabled, className, children, ...buttonProps },
    ref
  ) => (
    <button
      ref={ref}
      type="button"
      aria-label={`${label}: ${value || `Choose ${label.toLowerCase()}`}`}
      {...buttonProps}
      disabled={disabled}
      className={cn(
        "relative inline-flex h-[26px] items-center gap-1.5 rounded-full border-0 bg-control px-2.5 text-[12px] text-muted-foreground shadow-chip after:absolute after:-inset-y-[7px] after:inset-x-0 after:content-['']",
        'transition-[color,background-color,box-shadow,transform,max-width] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] hover:bg-control-hover hover:text-foreground hover:shadow-chip-hover active:scale-[0.96] motion-reduce:transition-none',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35 focus-visible:ring-offset-1',
        // Closed: share the row (chat shuffle pill). Open/editing: expand to full label.
        open
          ? 'min-w-max max-w-none shrink-0 bg-control-hover text-foreground shadow-chip-active'
          : 'min-w-0 max-w-[min(10.5rem,100%)]',
        'aria-invalid:outline aria-invalid:outline-1 aria-invalid:outline-red-500/40 aria-invalid:outline-offset-2',
        disabled && 'cursor-not-allowed opacity-50',
        className
      )}
    >
      {children ?? (
        <>
          {typeof icon === 'string' ? (
            <VestryIcon name={icon} size={16} />
          ) : icon ? (
            <HugeiconsIcon
              icon={icon}
              size={14}
              strokeWidth={1.7}
              className="shrink-0"
              aria-hidden
            />
          ) : null}
          {previousValue ? (
            <del
              title={previousValue}
              className="min-w-0 truncate text-subtle decoration-disabled"
            >
              {previousValue}
            </del>
          ) : null}
          <span
            className={cn(
              value && 'font-medium text-strong',
              open ? 'whitespace-nowrap' : 'min-w-0 truncate'
            )}
          >
            {value || label}
          </span>
        </>
      )}
    </button>
  )
)
AttributeChip.displayName = 'AttributeChip'
