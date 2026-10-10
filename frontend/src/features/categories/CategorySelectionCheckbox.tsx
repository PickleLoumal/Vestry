import { cn } from '@/lib/utils'
import { MinusSignIcon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import * as CheckboxPrimitive from '@radix-ui/react-checkbox'

type CategorySelectionCheckboxProps = {
  checked: boolean | 'indeterminate'
  onCheckedChange: () => void
  label: string
  className?: string
}

export function CategorySelectionCheckbox({
  checked,
  onCheckedChange,
  label,
  className,
}: CategorySelectionCheckboxProps) {
  return (
    <CheckboxPrimitive.Root
      checked={checked}
      onCheckedChange={onCheckedChange}
      aria-label={label}
      className={cn(
        'grid size-3.5 shrink-0 place-items-center rounded-[4px] border border-border-strong bg-background text-inverse-foreground outline-none transition-[background-color,border-color,box-shadow,opacity]',
        'data-[state=checked]:border-foreground data-[state=checked]:bg-inverse',
        'data-[state=indeterminate]:border-subtle data-[state=indeterminate]:bg-zinc-400',
        'focus-visible:ring-2 focus-visible:ring-subtle/40 data-[state=indeterminate]:focus-visible:ring-subtle/30',
        className
      )}
    >
      <CheckboxPrimitive.Indicator className="grid place-items-center">
        <span
          className="grid place-items-center"
          data-category-selection-icon={checked === 'indeterminate' ? 'minus' : 'tick'}
        >
          <HugeiconsIcon
            icon={checked === 'indeterminate' ? MinusSignIcon : Tick02Icon}
            size={11}
            strokeWidth={checked === 'indeterminate' ? 2 : 2.2}
            aria-hidden
          />
        </span>
      </CheckboxPrimitive.Indicator>
    </CheckboxPrimitive.Root>
  )
}
