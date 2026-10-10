import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
  VestrySelectionMenuSearchInput,
} from '@/components/ui/vestry-selection-menu'
import { workspaceAccountFormSelectTriggerClassName } from '@/components/ui/workspace-form-dialog'
import { cn } from '@/lib/utils'
import { PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useState } from 'react'

export type VestryMultiSelectionOption = {
  value: string
  label: string
  badge?: string
  disabled?: boolean
  ariaLabel: string
}

export function VestryMultiSelection({
  selectedValues,
  options,
  search,
  onSearchChange,
  onToggle,
  placeholder,
  searchPlaceholder,
  emptyText,
  ariaLabel,
  ariaInvalid = false,
  loading = false,
  error = false,
  onRetry,
  triggerClassName,
  triggerVariant = 'summary',
  disabled = false,
}: {
  selectedValues: string[]
  options: VestryMultiSelectionOption[]
  search: string
  onSearchChange: (value: string) => void
  onToggle: (value: string, selected: boolean) => void
  placeholder: string
  searchPlaceholder: string
  emptyText: string
  ariaLabel: string
  ariaInvalid?: boolean
  loading?: boolean
  error?: boolean
  onRetry?: () => void
  triggerClassName?: string
  triggerVariant?: 'summary' | 'add'
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const contentId = `${ariaLabel.toLowerCase().replaceAll(' ', '-')}-menu`
  const selectedCount = selectedValues.length
  const orderedOptions = useMemo(
    () =>
      [...options].sort(
        (left, right) =>
          Number(selectedValues.includes(right.value)) - Number(selectedValues.includes(left.value))
      ),
    [options, selectedValues]
  )

  return (
    <Popover
      open={disabled ? false : open}
      onOpenChange={(nextOpen) => {
        if (disabled) return
        setOpen(nextOpen)
        if (!nextOpen) onSearchChange('')
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          // biome-ignore lint/a11y/useSemanticElements: multi-select popover follows the ARIA combobox button pattern.
          role="combobox"
          aria-expanded={open}
          aria-controls={contentId}
          aria-label={ariaLabel}
          aria-invalid={ariaInvalid || undefined}
          disabled={disabled}
          className={cn(
            workspaceAccountFormSelectTriggerClassName,
            'flex h-11 w-full items-center justify-between gap-3 rounded-[14px] border-border bg-background px-4 text-left text-[13px] shadow-[0_1px_2px_rgba(0,0,0,calc(0.025*var(--shadow-strength)))] transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong/60',
            triggerVariant === 'add' &&
              'size-7 justify-center rounded-[8px] border-0 bg-transparent p-0 shadow-none hover:bg-muted hover:text-foreground',
            disabled && 'cursor-not-allowed opacity-50',
            triggerClassName
          )}
        >
          {triggerVariant === 'add' ? (
            <HugeiconsIcon
              icon={PlusSignIcon}
              size={16}
              strokeWidth={1.8}
              className="text-muted-foreground"
              aria-hidden
            />
          ) : (
            <>
              <span className={cn('min-w-0 truncate', selectedCount === 0 && 'text-subtle')}>
                {selectedCount === 0 ? placeholder : `${selectedCount} selected`}
              </span>
              <HugeiconsIcon
                icon={ArrowDown01Icon}
                size={14}
                strokeWidth={1.8}
                className="shrink-0 text-subtle"
                aria-hidden
              />
            </>
          )}
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        id={contentId}
        align={triggerVariant === 'add' ? 'end' : 'start'}
        side="bottom"
        sideOffset={6}
        className="w-[var(--radix-popover-trigger-width)] min-w-[260px] overflow-hidden pt-1 pb-1"
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
      >
        <div className="flex max-h-[min(22rem,var(--radix-popover-content-available-height,22rem))] flex-col">
          <VestrySelectionMenuSearchInput
            autoFocus
            value={search}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder={searchPlaceholder}
            aria-label={searchPlaceholder}
          />
          <div className="-mx-3 min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-contain px-1 scrollbar-hide">
            {loading ? (
              <p className="px-2 py-3 text-[12px] text-subtle">Loading…</p>
            ) : error ? (
              <div className="px-2 py-3">
                <p className="text-[12px] text-red-ink">Could not load options.</p>
                {onRetry ? (
                  <button
                    type="button"
                    className="mt-1 text-[11px] font-medium text-secondary-text hover:text-foreground"
                    onClick={onRetry}
                  >
                    Try again
                  </button>
                ) : null}
              </div>
            ) : orderedOptions.length === 0 ? (
              <p className="px-2 py-3 text-[12px] text-subtle">{emptyText}</p>
            ) : (
              orderedOptions.map((option) => {
                const selected = selectedValues.includes(option.value)
                return (
                  <VestrySelectionMenuOption
                    key={option.value}
                    className="mx-0 w-full"
                    label={option.label}
                    value={option.badge}
                    selected={selected}
                    disabled={option.disabled}
                    aria-label={option.ariaLabel}
                    onSelect={() => onToggle(option.value, !selected)}
                  />
                )
              })
            )}
          </div>
        </div>
      </VestrySelectionMenuContent>
    </Popover>
  )
}
