import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import type { IconSvgElement } from '@hugeicons/react'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ComponentPropsWithoutRef, ReactNode } from 'react'

const PILL_SHELL =
  'absolute bottom-6 right-6 z-40 flex items-center gap-1 rounded-full bg-background/95 p-1.5 pl-1.5 ' +
  'shadow-[0_1px_2px_rgba(0,0,0,calc(0.06*var(--shadow-strength))),0_10px_30px_-12px_rgba(0,0,0,calc(0.22*var(--shadow-strength)))] backdrop-blur-xl'

export function CsvImportConfirmPillShell({
  children,
  className,
  ...props
}: ComponentPropsWithoutRef<'div'>) {
  return (
    <div className={cn(PILL_SHELL, className)} {...props}>
      {children}
    </div>
  )
}

/**
 * Floating bottom-right confirm pill shared by Mapping / Accounts / Categories /
 * Review. Left slot is the stage count (or status); right is the primary CTA.
 */
export function CsvImportConfirmPill({
  countLabel,
  countIcon,
  actionLabel,
  disabled,
  onAction,
  showActionArrow = true,
  secondaryAction,
  className,
  ...props
}: {
  countLabel: ReactNode
  /** Same slot as Review’s status icon (left of the count copy). */
  countIcon?: IconSvgElement
  actionLabel: string
  disabled?: boolean
  onAction: () => void
  showActionArrow?: boolean
  secondaryAction?: {
    label: string
    disabled?: boolean
    onClick: () => void
  }
  className?: string
} & Omit<ComponentPropsWithoutRef<'div'>, 'children' | 'className'>) {
  return (
    <CsvImportConfirmPillShell className={className} {...props}>
      {secondaryAction ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={secondaryAction.disabled}
          onClick={secondaryAction.onClick}
          className="h-7 rounded-full px-2.5 text-[12px]"
        >
          {secondaryAction.label}
        </Button>
      ) : null}
      <p className="flex items-center gap-1.5 whitespace-nowrap px-1.5 text-[12px] font-medium tabular-nums text-strong">
        {countIcon ? (
          <HugeiconsIcon
            icon={countIcon}
            size={13}
            strokeWidth={1.8}
            className="shrink-0 text-emerald-ink"
            aria-hidden
          />
        ) : null}
        {countLabel}
      </p>
      <Button
        type="button"
        size="sm"
        disabled={disabled}
        onClick={onAction}
        className="h-7 rounded-full px-2.5 text-[12px]"
      >
        {actionLabel}
        {showActionArrow ? (
          <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
        ) : null}
      </Button>
    </CsvImportConfirmPillShell>
  )
}

export function csvImportCountLabel(count: number, singular: string, plural: string): string {
  const noun = count === 1 ? singular : plural
  return `${count.toLocaleString()} ${noun}`
}
