import { Input } from '@/components/ui/Input'
import { cn } from '@/lib/utils'
import { Search01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { forwardRef, type ComponentPropsWithoutRef } from 'react'

export interface VestrySearchInputProps
  extends Omit<ComponentPropsWithoutRef<'input'>, 'type'> {
  label: string
  containerClassName?: string
}

/** Canonical Vestry search field with an inset icon and accessible label. */
export const VestrySearchInput = forwardRef<HTMLInputElement, VestrySearchInputProps>(
  ({ label, containerClassName, className, ...props }, ref) => (
    <label className={cn('relative block', containerClassName)}>
      <HugeiconsIcon
        icon={Search01Icon}
        size={14}
        strokeWidth={1.7}
        className="pointer-events-none absolute left-3.5 top-1/2 z-10 -translate-y-1/2 text-zinc-400"
        aria-hidden
      />
      <span className="sr-only">{label}</span>
      <Input
        ref={ref}
        type="search"
        aria-label={label}
        className={cn(
          'h-9 rounded-full border-zinc-200 bg-white py-0 pl-9 pr-4 text-[13px] shadow-none placeholder:text-zinc-400',
          'focus-visible:border-zinc-400 focus-visible:ring-0 focus-visible:ring-offset-0',
          '[&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none',
          className
        )}
        {...props}
      />
    </label>
  )
)

VestrySearchInput.displayName = 'VestrySearchInput'
