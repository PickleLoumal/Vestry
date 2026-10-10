import { Button, workspaceAddButtonClassName } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { VestrySelectionPill } from '@/components/ui/VestrySelectionPill'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { PlusSignIcon, Search01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import type { CategoryType } from './types'

const TYPE_FILTER_OPTIONS: Array<{ value: 'all' | CategoryType; label: string }> = [
  { value: 'all', label: 'All' },
  { value: 'expense', label: 'Expense' },
  { value: 'income', label: 'Income' },
]

type CategoriesToolbarProps = {
  query: string
  typeFilter: 'all' | CategoryType
  onQueryChange: (value: string) => void
  onTypeFilterChange: (value: 'all' | CategoryType) => void
  onNewGroup: () => void
  onNewLabel: () => void
  disableNewLabel?: boolean
  disabled?: boolean
}

export function CategoriesToolbar({
  query,
  typeFilter,
  onQueryChange,
  onTypeFilterChange,
  onNewGroup,
  onNewLabel,
  disableNewLabel = false,
  disabled = false,
}: CategoriesToolbarProps) {
  const [typeMenuOpen, setTypeMenuOpen] = useState(false)
  const typeFilterLabel =
    TYPE_FILTER_OPTIONS.find((option) => option.value === typeFilter)?.label ?? 'All'

  return (
    <div className="flex flex-wrap items-center gap-2">
      <label className="relative w-80 max-w-full flex-none">
        <HugeiconsIcon
          icon={Search01Icon}
          size={14}
          strokeWidth={1.7}
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-subtle"
        />
        <span className="sr-only">Filter by name</span>
        <input
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
          placeholder="Filter by name..."
          disabled={disabled}
          className="h-8 w-full rounded-lg border border-border bg-background pl-8 pr-3 text-[13px] text-foreground outline-none placeholder:text-subtle focus:border-subtle"
        />
      </label>

      <Popover open={typeMenuOpen} onOpenChange={setTypeMenuOpen}>
        <PopoverTrigger asChild>
          <VestrySelectionPill
            label={typeFilterLabel}
            open={typeMenuOpen}
            disabled={disabled}
            aria-label="Filter by type"
          />
        </PopoverTrigger>
        <VestrySelectionMenuContent align="start" className="w-[132px]">
          <VestrySelectionMenuLabel>Type</VestrySelectionMenuLabel>
          {TYPE_FILTER_OPTIONS.map((option) => (
            <VestrySelectionMenuOption
              key={option.value}
              label={option.label}
              selected={option.value === typeFilter}
              onSelect={() => {
                onTypeFilterChange(option.value)
                setTypeMenuOpen(false)
              }}
            />
          ))}
        </VestrySelectionMenuContent>
      </Popover>

      <div className="ml-auto flex items-center gap-2">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={disabled}
          onClick={onNewGroup}
          className="h-7 rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] px-2.5 text-[12px]"
        >
          New category
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={disabled || disableNewLabel}
          onClick={onNewLabel}
          className={workspaceAddButtonClassName}
        >
          <HugeiconsIcon
            icon={PlusSignIcon}
            size={14}
            strokeWidth={1.8}
            className="shrink-0 text-muted-foreground"
            aria-hidden
          />
          New subcategory
        </Button>
      </div>
    </div>
  )
}
