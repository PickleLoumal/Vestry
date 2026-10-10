import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import type { CsvImportRow, CsvImportRowTransactionType } from './types'

export const CSV_IMPORT_TRANSACTION_TYPE_OPTIONS: Array<{
  value: CsvImportRowTransactionType
  label: string
}> = [
  { value: 'expense', label: 'Expense' },
  { value: 'income', label: 'Income' },
  { value: 'transfer', label: 'Transfer' },
]

/** Shared transaction type pill used in both the queue and row detail. */
export function CsvImportTransactionTypeSelect({
  row,
  pending,
  onUpdateTransactionType,
}: {
  row: CsvImportRow
  pending: boolean
  onUpdateTransactionType: (transactionType: CsvImportRowTransactionType) => void
}) {
  const [open, setOpen] = useState(false)
  const value =
    row.transaction_type === 'expense' ||
    row.transaction_type === 'income' ||
    row.transaction_type === 'transfer'
      ? row.transaction_type
      : ''
  const filled = Boolean(value)
  const displayLabel =
    CSV_IMPORT_TRANSACTION_TYPE_OPTIONS.find((option) => option.value === value)?.label ??
    'Choose type'

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={pending}
          aria-label={`Transaction type for row ${row.row_number}`}
          aria-expanded={open}
          data-testid={`csv-row-${row.id}-transaction-type`}
          className={cn(
            'inline-flex h-6 shrink-0 items-center gap-1 rounded-full bg-background py-0 pl-2.5 pr-2 text-[12px] font-medium outline-none transition-[border-color,background-color,color] focus-visible:ring-2 focus-visible:ring-border disabled:pointer-events-none disabled:opacity-40',
            filled
              ? 'border-[0.5px] border-black/[0.08] text-strong hover:bg-surface-soft'
              : 'border border-dashed border-border-strong text-muted-foreground hover:border-subtle'
          )}
        >
          <span className="whitespace-nowrap">{displayLabel}</span>
          <HugeiconsIcon
            icon={ArrowDown01Icon}
            size={11}
            strokeWidth={1.7}
            className="shrink-0 text-strong"
            aria-hidden
          />
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        side="bottom"
        sideOffset={8}
        aria-label={`Choose transaction type for row ${row.row_number}`}
        className="w-[174px]"
      >
        <VestrySelectionMenuLabel>Transaction type</VestrySelectionMenuLabel>
        {CSV_IMPORT_TRANSACTION_TYPE_OPTIONS.map((option) => (
          <VestrySelectionMenuOption
            key={option.value}
            label={option.label}
            selected={option.value === value}
            onSelect={() => {
              onUpdateTransactionType(option.value)
              setOpen(false)
            }}
          />
        ))}
      </VestrySelectionMenuContent>
    </Popover>
  )
}
