import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { cn } from '@/lib/utils'
import { Cancel01Icon, PlusSignIcon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ButtonHTMLAttributes, type ReactNode, forwardRef } from 'react'

/** Empty meta control: dashed “add” affordance. */
export const META_PILL_EMPTY =
  'border border-dashed border-border-strong text-muted-foreground hover:border-subtle hover:text-strong'
/** Filled meta control: solid outline + still editable (matches CurrencyPicker pill). */
export const META_PILL_FILLED =
  'border-[0.5px] border-border/70 dark:border-border-strong text-strong hover:bg-surface-soft'
export const META_PILL_BASE =
  'inline-flex h-6 items-center gap-1.5 rounded-full bg-background px-2.5 text-[12px] font-medium transition-[background-color,border-color,color,transform] active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40'

export function metaPillClassName(filled: boolean, className?: string) {
  return cn(META_PILL_BASE, filled ? META_PILL_FILLED : META_PILL_EMPTY, className)
}

export function metaPillInputClassName(filled: boolean, className?: string) {
  return cn(
    'h-6 rounded-full bg-background px-2.5 text-[12px] text-strong outline-none focus-visible:ring-2 focus-visible:ring-border',
    filled ? 'border-[0.5px] border-black/[0.08]' : 'border border-dashed border-border-strong',
    className
  )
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
    {meta ? <span className="shrink-0 tabular-nums text-[11px] text-subtle">{meta}</span> : null}
    <HugeiconsIcon
      icon={ArrowDown01Icon}
      size={11}
      strokeWidth={1.7}
      className="shrink-0 text-strong"
      aria-hidden
    />
  </button>
))
MetaFilledPill.displayName = 'MetaFilledPill'

/**
 * Proposed meta value. The dashed shell distinguishes an unapplied suggestion
 * from a persisted value; accept/reject actions are identical in queue and detail.
 */
export function MetaSuggestionPill({
  children,
  confirmLabel,
  dismissLabel,
  disabled,
  onConfirm,
  onDismiss,
  className,
}: {
  children: ReactNode
  confirmLabel: string
  dismissLabel: string
  disabled?: boolean
  onConfirm: () => void
  onDismiss: () => void
  className?: string
}) {
  return (
    <span
      className={cn(
        'inline-flex h-6 min-w-0 shrink-0 items-center gap-1 rounded-full border border-dashed border-border-strong bg-background pl-2.5 pr-1 text-[12px] font-normal tracking-normal text-strong',
        className
      )}
    >
      <span className="flex min-w-0 items-center gap-1.5 overflow-hidden">{children}</span>
      <span className="ml-0.5 flex shrink-0 items-center">
        <button
          type="button"
          aria-label={confirmLabel}
          title={confirmLabel}
          disabled={disabled}
          onClick={onConfirm}
          className="grid size-5 place-items-center rounded-full text-subtle transition-[background-color,color,transform] hover:bg-muted hover:text-foreground active:scale-[0.94] disabled:pointer-events-none disabled:opacity-40"
        >
          <HugeiconsIcon icon={Tick02Icon} size={12} strokeWidth={2} aria-hidden />
        </button>
        <button
          type="button"
          aria-label={dismissLabel}
          title={dismissLabel}
          disabled={disabled}
          onClick={onDismiss}
          className="grid size-5 place-items-center rounded-full text-subtle transition-[background-color,color,transform] hover:bg-muted hover:text-foreground active:scale-[0.94] disabled:pointer-events-none disabled:opacity-40"
        >
          <HugeiconsIcon icon={Cancel01Icon} size={11} strokeWidth={2} aria-hidden />
        </button>
      </span>
    </span>
  )
}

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
        'inline-flex h-6 max-w-full items-center gap-1.5 rounded-full border-[0.5px] border-border/70 dark:border-border-strong bg-background px-2.5 text-[12px] font-medium text-strong',
        className
      )}
    >
      {leading}
      <span className="min-w-0 truncate">{label}</span>
      {meta ? (
        <span className="shrink-0 tabular-nums text-[11px] text-subtle">{meta}</span>
      ) : null}
    </span>
  )
}
