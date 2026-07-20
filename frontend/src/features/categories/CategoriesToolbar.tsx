import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import {
  Search01Icon,
} from '@hugeicons/core-free-icons'
import {
  ArrowDown01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { CategoryType } from './types'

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
  return (
    <div className="flex flex-wrap items-center gap-2">
      <label className="relative w-80 max-w-full flex-none">
        <HugeiconsIcon
          icon={Search01Icon}
          size={14}
          strokeWidth={1.7}
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-zinc-400"
        />
        <span className="sr-only">Filter by name</span>
        <input
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
          placeholder="Filter by name..."
          disabled={disabled}
          className="h-8 w-full rounded-lg border border-zinc-200 bg-white pl-8 pr-3 text-[13px] text-zinc-900 outline-none placeholder:text-zinc-400 focus:border-zinc-400"
        />
      </label>

      <div className="relative w-28 shrink-0">
        <select
          value={typeFilter}
          onChange={(event) => onTypeFilterChange(event.target.value as 'all' | CategoryType)}
          disabled={disabled}
          className="h-8 w-full appearance-none rounded-lg border border-zinc-200 bg-white pr-8 pl-3 text-[13px] text-zinc-700 outline-none focus:border-zinc-400"
          aria-label="Filter by type"
        >
          <option value="all">All</option>
          <option value="expense">Expense</option>
          <option value="income">Income</option>
        </select>
        <HugeiconsIcon
          icon={ArrowDown01Icon}
          size={12}
          strokeWidth={1.8}
          className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-500"
          data-category-type-chevron
          aria-hidden
        />
      </div>

      <div className="ml-auto flex items-center gap-2">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={disabled}
          onClick={onNewGroup}
          className="h-7 rounded-lg px-2.5 text-[12px]"
        >
          New group
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={disabled || disableNewLabel}
          onClick={onNewLabel}
          className={cn(
            'h-7 rounded-lg bg-zinc-900 px-2.5 text-[12px] text-white hover:bg-zinc-800',
            (disabled || disableNewLabel) && 'opacity-50'
          )}
        >
          New label
        </Button>
      </div>
    </div>
  )
}
