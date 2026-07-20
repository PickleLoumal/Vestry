import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { cn } from '@/lib/utils'
import { PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ButtonHTMLAttributes, type ReactNode, forwardRef } from 'react'

/** Empty meta control: dashed “add” affordance. */
export const META_PILL_EMPTY =
  'border border-dashed border-zinc-300 text-zinc-500 hover:border-zinc-400 hover:text-zinc-800'
/** Filled meta control: solid outline + still editable (matches CurrencyPicker pill). */
export const META_PILL_FILLED = 'border-[0.5px] border-black/[0.08] text-zinc-700 hover:bg-zinc-50'
export const META_PILL_BASE =
  'inline-flex h-6 items-center gap-1.5 rounded-full bg-white px-2.5 text-[12px] font-medium transition-[background-color,border-color,color,transform] active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40'

export function metaPillClassName(filled: boolean, className?: string) {
  return cn(META_PILL_BASE, filled ? META_PILL_FILLED : META_PILL_EMPTY, className)
}

export function AddValuePill({
  label,
  disabled,
  onClick,
  ariaLabel,
}: {
  label: string
  disabled?: boolean
  onClick: () => void
  ariaLabel?: string
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      aria-label={ariaLabel ?? label}
      className={metaPillClassName(false)}
    >
      <HugeiconsIcon icon={PlusSignIcon} size={11} strokeWidth={1.9} aria-hidden />
      <span className="truncate">{label}</span>
    </button>
  )
}

/** Empty dashed “+ Add …” trigger for CategoryPicker / account pickers. */
export const DashedAddPill = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & { label: string }
>(({ label, className, ...props }, ref) => (
  <button ref={ref} type="button" {...props} className={metaPillClassName(false, className)}>
    <HugeiconsIcon icon={PlusSignIcon} size={11} strokeWidth={1.9} aria-hidden />
    <span className="truncate">{label}</span>
  </button>
))
DashedAddPill.displayName = 'DashedAddPill'

/** Filled solid pill with chevron — value is set but still editable. */
export const MetaFilledPill = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & {
    label: string
    leading?: ReactNode
    /** Secondary identity (e.g. masked card last4). */
    meta?: string | null
  }
>(({ label, leading, meta, className, ...props }, ref) => (
  <button
    ref={ref}
    type="button"
    {...props}
    className={metaPillClassName(true, cn('max-w-full pr-2', className))}
  >
    {leading}
    <span className="min-w-0 truncate">{label}</span>
    {meta ? <span className="shrink-0 tabular-nums text-[11px] text-zinc-400">{meta}</span> : null}
    <HugeiconsIcon
      icon={ArrowDown01Icon}
      size={11}
      strokeWidth={1.7}
      className="shrink-0 text-zinc-700"
      aria-hidden
    />
  </button>
))
MetaFilledPill.displayName = 'MetaFilledPill'

/** Filled identity pill. Non-interactive — same shell as MetaFilledPill, no chevron. */
export function MetaStaticPill({
  label,
  leading,
  meta,
  testId = 'category-parent-pill',
  className,
}: {
  label: string
  leading?: ReactNode
  /** Secondary identity (e.g. masked card last4). */
  meta?: string | null
  testId?: string
  className?: string
}) {
  return (
    <span
      data-testid={testId}
      className={cn(
        'inline-flex h-6 max-w-full items-center gap-1.5 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] font-medium text-zinc-700',
        className
      )}
    >
      {leading}
      <span className="min-w-0 truncate">{label}</span>
      {meta ? <span className="shrink-0 tabular-nums text-[11px] text-zinc-400">{meta}</span> : null}
    </span>
  )
}
