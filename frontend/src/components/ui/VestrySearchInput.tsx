import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { Input } from '@/components/ui/Input'
import { cn } from '@/lib/utils'
import { Cancel01Icon, Search01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ComponentPropsWithoutRef, forwardRef } from 'react'

export interface VestrySearchInputProps extends Omit<ComponentPropsWithoutRef<'input'>, 'type'> {
  label: string
  containerClassName?: string
  onClear?: () => void
  clearLabel?: string
  iconLibrary?: 'classic' | 'vestry'
}

/** Canonical Vestry search field with an inset icon and accessible label. */
export const VestrySearchInput = forwardRef<HTMLInputElement, VestrySearchInputProps>(
  (
    {
      label,
      containerClassName,
      className,
      onClear,
      clearLabel = 'Clear search',
      iconLibrary = 'classic',
      ...props
    },
    ref
  ) => (
    <div className={cn('relative block', containerClassName)}>
      {iconLibrary === 'vestry' ? (
        <NavigationIcon
          icon="search"
          classicIcon={Search01Icon}
          size={14}
          className="pointer-events-none absolute left-3.5 top-1/2 z-10 -translate-y-1/2 text-subtle"
          aria-hidden
        />
      ) : (
        <HugeiconsIcon
          icon={Search01Icon}
          size={14}
          strokeWidth={1.7}
          className="pointer-events-none absolute left-3.5 top-1/2 z-10 -translate-y-1/2 text-subtle"
          aria-hidden
        />
      )}
      <Input
        ref={ref}
        type="search"
        aria-label={label}
        className={cn(
          'h-9 rounded-full border-border bg-background py-0 pl-9 pr-4 text-[13px] shadow-none placeholder:text-subtle',
          'focus-visible:border-subtle focus-visible:ring-0 focus-visible:ring-offset-0',
          '[&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none',
          onClear && 'pr-9',
          className
        )}
        {...props}
      />
      {onClear && Boolean(props.value) && (
        <button
          type="button"
          aria-label={clearLabel}
          onClick={onClear}
          disabled={props.disabled}
          className="absolute right-2 top-1/2 flex size-6 -translate-y-1/2 items-center justify-center rounded-full text-subtle hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
        >
          <span className="flex size-3.5 items-center justify-center rounded-full bg-current">
            {iconLibrary === 'vestry' ? (
              <NavigationIcon
                icon="ui_close"
                classicIcon={Cancel01Icon}
                size={10}
                className="text-background"
                aria-hidden
              />
            ) : (
              <HugeiconsIcon
                icon={Cancel01Icon}
                size={10}
                strokeWidth={2}
                className="text-background"
                aria-hidden
              />
            )}
          </span>
        </button>
      )}
    </div>
  )
)

VestrySearchInput.displayName = 'VestrySearchInput'
