import { Button } from '@/components/ui/Button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import {
  Cancel01Icon,
  CommandIcon,
  Delete02Icon,
  FolderMinusIcon,
  FolderTransferIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import type { CategoryRecord } from './types'

type CategoryBulkBarProps = {
  selectedCount: number
  roots: CategoryRecord[]
  onClear: () => void
  onDelete: () => void
  onChangeGroup: (parentId: string | null) => void
  busy?: boolean
  className?: string
}

export function CategoryBulkBar({
  selectedCount,
  roots,
  onClear,
  onDelete,
  onChangeGroup,
  busy = false,
  className,
}: CategoryBulkBarProps) {
  const [actionsOpen, setActionsOpen] = useState(false)

  if (selectedCount === 0) return null

  const changeGroup = (parentId: string | null) => {
    setActionsOpen(false)
    onChangeGroup(parentId)
  }

  const deleteSelection = () => {
    setActionsOpen(false)
    onDelete()
  }

  return (
    <div
      className={cn(
        'absolute bottom-6 left-1/2 z-40 flex -translate-x-1/2 items-center gap-1 rounded-full border border-border/90 bg-background/95 p-1.5 pl-4 shadow-[0_12px_36px_-12px_rgba(0,0,0,calc(0.28*var(--shadow-strength)))] backdrop-blur-xl',
        className
      )}
      data-category-selection-toolbar
    >
      <span className="mr-1 whitespace-nowrap text-[12px] font-medium text-strong">
        {selectedCount} selected
      </span>

      <Popover open={actionsOpen} onOpenChange={setActionsOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            className="h-7 rounded-full border-border bg-background px-2.5 text-[12px] text-strong shadow-none"
          >
            <HugeiconsIcon icon={CommandIcon} size={12} strokeWidth={1.8} aria-hidden />
            Actions
          </Button>
        </PopoverTrigger>
        <PopoverContent
          side="top"
          align="center"
          sideOffset={10}
          className="w-80 rounded-2xl border-border bg-background p-2 shadow-[0_18px_54px_-18px_rgba(0,0,0,calc(0.35*var(--shadow-strength)))]"
          data-category-actions-menu
        >
          <div className="px-2 pb-2 pt-1">
            <p className="text-[12px] font-medium text-foreground">Selected category actions</p>
            <p className="mt-0.5 text-[11px] text-subtle">{selectedCount} selected</p>
          </div>

          <div className="border-t border-border-soft pt-1">
            <p className="px-2 py-1.5 text-[10px] font-medium text-subtle">Change group</p>
            <div className="max-h-48 overflow-y-auto">
              <button
                type="button"
                disabled={busy}
                onClick={() => changeGroup(null)}
                className="flex h-9 w-full items-center gap-2 rounded-[10px] px-2 text-left text-[12px] text-strong transition-colors hover:bg-surface-soft disabled:opacity-50"
              >
                <HugeiconsIcon
                  icon={FolderMinusIcon}
                  size={14}
                  strokeWidth={1.7}
                  className="text-subtle"
                  aria-hidden
                />
                No group
              </button>
              {roots.map((root) => (
                <button
                  key={root.id}
                  type="button"
                  disabled={busy}
                  onClick={() => changeGroup(root.id)}
                  aria-label={`Move selected to ${root.name}`}
                  className="flex h-9 w-full items-center gap-2 rounded-[10px] px-2 text-left text-[12px] text-strong transition-colors hover:bg-surface-soft disabled:opacity-50"
                >
                  <HugeiconsIcon
                    icon={FolderTransferIcon}
                    size={14}
                    strokeWidth={1.7}
                    className="text-subtle"
                    aria-hidden
                  />
                  <span className="min-w-0 flex-1 truncate">{root.name}</span>
                </button>
              ))}
            </div>
          </div>

          <div className="mt-1 border-t border-border-soft pt-1">
            <button
              type="button"
              disabled={busy}
              onClick={deleteSelection}
              className="flex h-9 w-full items-center gap-2 rounded-[10px] px-2 text-left text-[12px] text-red-ink transition-colors hover:bg-red-soft disabled:opacity-50"
            >
              <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.7} aria-hidden />
              Delete selected
            </button>
          </div>
        </PopoverContent>
      </Popover>

      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        disabled={busy}
        onClick={onClear}
        className="size-7 rounded-full text-subtle hover:bg-muted hover:text-strong"
        aria-label="Clear selection"
      >
        <HugeiconsIcon icon={Cancel01Icon} size={13} strokeWidth={1.8} />
      </Button>
    </div>
  )
}
