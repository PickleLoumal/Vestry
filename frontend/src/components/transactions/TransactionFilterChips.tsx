import { cn } from '@/lib/utils'
import {
  Cancel01Icon,
  HashtagIcon,
  Layers01Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { type ReactNode, useState } from 'react'
import { Popover, PopoverTrigger } from '../ui/popover'
import { VestrySelectionMenuContent, VestrySelectionMenuOption } from '../ui/vestry-selection-menu'
import type { TransactionFilterOperator } from './api'

/** Emil ease-out — keep chip enter/exit inside the UI budget (<300ms). */
const CHIP_EASE_OUT = [0.23, 1, 0.32, 1] as const
const CHIP_EASE_IN = [0.4, 0, 1, 1] as const

export function TransactionFilterChipSegment({
  children,
  className,
  edge = 'mid',
}: {
  children: ReactNode
  className?: string
  edge?: 'start' | 'mid' | 'end'
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center self-stretch px-2 text-[11px] font-medium leading-4 tracking-[-0.01em]',
        edge !== 'start' && 'border-l border-border/90',
        className
      )}
    >
      {children}
    </span>
  )
}

export function TransactionFilterChipShell({
  children,
  className,
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <div
      data-transaction-filter-chip
      className={cn(
        'inline-flex h-6 max-w-full items-center overflow-hidden rounded-full border border-border/90 bg-background text-strong',
        className
      )}
    >
      {children}
    </div>
  )
}

export function TransactionFilterChip({
  fieldLabel,
  fieldIcon,
  values,
  pluralLabel,
  operator,
  onOperatorChange,
  onValueClick,
  onClear,
  clearLabel,
}: {
  fieldLabel: string
  fieldIcon: ReactNode
  values: string[]
  pluralLabel: string
  operator: TransactionFilterOperator
  onOperatorChange?: (operator: TransactionFilterOperator) => void
  onValueClick?: () => void
  onClear: () => void
  clearLabel: string
}) {
  const [operatorOpen, setOperatorOpen] = useState(false)
  const operatorLabel = operator === 'not' ? 'is not' : values.length === 1 ? 'is' : 'is any of'
  const value = values.length <= 3 ? values.join(', ') : `${values.length} ${pluralLabel}`

  const chooseOperator = (next: TransactionFilterOperator) => {
    onOperatorChange?.(next)
    setOperatorOpen(false)
  }

  return (
    <TransactionFilterChipShell>
      <TransactionFilterChipSegment edge="start" className="min-w-0 shrink-0 gap-1 text-strong">
        <span className="inline-flex size-3 shrink-0 items-center justify-center text-muted-foreground">
          {fieldIcon}
        </span>
        <span className="truncate">{fieldLabel}</span>
      </TransactionFilterChipSegment>
      {onOperatorChange ? (
        <Popover open={operatorOpen} onOpenChange={setOperatorOpen}>
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label={`Change ${fieldLabel} filter operator, currently ${operatorLabel}`}
              className="inline-flex items-center self-stretch border-l border-border/90 px-1.5 text-[11px] font-medium leading-4 tracking-[-0.01em] text-strong transition-colors hover:bg-surface-soft hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-border-strong data-[state=open]:bg-surface-soft data-[state=open]:text-foreground"
            >
              {operatorLabel}
            </button>
          </PopoverTrigger>
          <VestrySelectionMenuContent align="start" sideOffset={6} className="w-[132px] pt-1 pb-1">
            <VestrySelectionMenuOption
              label="is any of"
              selected={operator === 'any'}
              onSelect={() => chooseOperator('any')}
            />
            <VestrySelectionMenuOption
              label="is not"
              selected={operator === 'not'}
              onSelect={() => chooseOperator('not')}
            />
          </VestrySelectionMenuContent>
        </Popover>
      ) : (
        <TransactionFilterChipSegment>{operatorLabel}</TransactionFilterChipSegment>
      )}
      <TransactionFilterChipSegment className="min-w-0 text-strong">
        {onValueClick ? (
          <button
            type="button"
            onClick={onValueClick}
            aria-label={`Change ${fieldLabel} filter`}
            className="-mx-2 h-full truncate px-2 outline-none hover:bg-surface-soft focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-border-strong"
          >
            {value}
          </button>
        ) : (
          <span className="truncate">{value}</span>
        )}
      </TransactionFilterChipSegment>
      <button
        type="button"
        onClick={onClear}
        aria-label={clearLabel}
        title={clearLabel}
        className="inline-flex h-full shrink-0 items-center self-stretch border-l border-border/90 px-1.5 text-subtle transition-colors hover:bg-surface-soft hover:text-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-border-strong"
      >
        <HugeiconsIcon icon={Cancel01Icon} size={11} strokeWidth={1.9} aria-hidden />
      </button>
    </TransactionFilterChipShell>
  )
}

export function TransactionActiveFilterChips({
  accountLabel,
  onClearAccount,
  tagLabels,
  tagOperator,
  onTagOperatorChange,
  onClearTag,
  categoryLabels,
  categoryOperator,
  onCategoryOperatorChange,
  onClearCategory,
}: {
  accountLabel?: string | null
  onClearAccount?: () => void
  tagLabels: string[]
  tagOperator: TransactionFilterOperator
  onTagOperatorChange: (operator: TransactionFilterOperator) => void
  onClearTag: () => void
  categoryLabels: string[]
  categoryOperator: TransactionFilterOperator
  onCategoryOperatorChange: (operator: TransactionFilterOperator) => void
  onClearCategory: () => void
}) {
  const visible = tagLabels.length > 0 || categoryLabels.length > 0 || Boolean(accountLabel)
  const reduceMotion = useReducedMotion()
  const enterMs = reduceMotion ? 0.12 : 0.22
  const exitMs = reduceMotion ? 0.1 : 0.2
  const shiftY = reduceMotion ? 0 : -4
  const blurIn = reduceMotion ? 'blur(0px)' : 'blur(3px)'

  return (
    <AnimatePresence initial={false}>
      {visible ? (
        <motion.div
          key="transaction-active-filters"
          initial={{ height: 0, opacity: 0, y: shiftY, filter: blurIn }}
          animate={{
            height: 'auto',
            opacity: 1,
            y: 0,
            filter: 'blur(0px)',
            transition: { duration: enterMs, ease: CHIP_EASE_OUT },
          }}
          exit={{
            height: 0,
            opacity: 0,
            y: shiftY,
            filter: blurIn,
            transition: { duration: exitMs, ease: CHIP_EASE_IN },
          }}
          className="overflow-hidden will-change-[filter,opacity,transform]"
        >
          <section
            aria-label="Active filters"
            data-transaction-filter-chips
            className="mt-3 mb-3 flex flex-wrap items-center gap-1.5"
          >
            {accountLabel ? (
              <TransactionFilterChipShell>
                <TransactionFilterChipSegment edge="start" className="gap-1 text-strong">
                  <HugeiconsIcon icon={WalletCardsIcon} size={12} strokeWidth={1.8} aria-hidden />
                  Account
                </TransactionFilterChipSegment>
                <TransactionFilterChipSegment>is</TransactionFilterChipSegment>
                <TransactionFilterChipSegment className="min-w-0">
                  <span className="truncate">{accountLabel}</span>
                </TransactionFilterChipSegment>
                <button
                  type="button"
                  onClick={onClearAccount}
                  aria-label="Clear account filter"
                  title="Clear account filter"
                  className="inline-flex h-full shrink-0 items-center self-stretch border-l border-border/90 px-1.5 text-subtle transition-colors hover:bg-surface-soft hover:text-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-border-strong"
                >
                  <HugeiconsIcon icon={Cancel01Icon} size={11} strokeWidth={1.9} aria-hidden />
                </button>
              </TransactionFilterChipShell>
            ) : null}
            {tagLabels.length > 0 ? (
              <TransactionFilterChip
                fieldLabel="Tag"
                fieldIcon={
                  <HugeiconsIcon icon={HashtagIcon} size={12} strokeWidth={1.8} aria-hidden />
                }
                values={tagLabels}
                pluralLabel="tags"
                operator={tagOperator}
                onOperatorChange={onTagOperatorChange}
                onClear={onClearTag}
                clearLabel="Clear tag filter"
              />
            ) : null}
            {categoryLabels.length > 0 ? (
              <TransactionFilterChip
                fieldLabel="Category"
                fieldIcon={
                  <HugeiconsIcon icon={Layers01Icon} size={12} strokeWidth={1.8} aria-hidden />
                }
                values={categoryLabels}
                pluralLabel="categories"
                operator={categoryOperator}
                onOperatorChange={onCategoryOperatorChange}
                onClear={onClearCategory}
                clearLabel="Clear category filter"
              />
            ) : null}
          </section>
        </motion.div>
      ) : null}
    </AnimatePresence>
  )
}
