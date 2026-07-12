import { Button } from '@/components/ui/Button'
import type { CategoryRecord } from './types'

type CategoryBulkBarProps = {
  selectedCount: number
  roots: CategoryRecord[]
  onClear: () => void
  onDelete: () => void
  onChangeGroup: (parentId: string | null) => void
  busy?: boolean
}

export function CategoryBulkBar({
  selectedCount,
  roots,
  onClear,
  onDelete,
  onChangeGroup,
  busy = false,
}: CategoryBulkBarProps) {
  if (selectedCount === 0) return null

  return (
    <div className="sticky top-0 z-10 mb-3 flex flex-wrap items-center gap-2 rounded-xl border border-zinc-200 bg-zinc-50 px-3 py-2">
      <span className="text-[12px] font-medium text-zinc-700">{selectedCount} selected</span>
      <select
        disabled={busy}
        defaultValue=""
        onChange={(event) => {
          const value = event.target.value
          if (!value) return
          onChangeGroup(value === '__none__' ? null : value)
          event.currentTarget.value = ''
        }}
        className="h-7 rounded-lg border border-zinc-200 bg-white px-2 text-[12px] text-zinc-700"
        aria-label="Change group for selected"
      >
        <option value="" disabled>
          Change group…
        </option>
        <option value="__none__">No group</option>
        {roots.map((root) => (
          <option key={root.id} value={root.id}>
            {root.name}
          </option>
        ))}
      </select>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        disabled={busy}
        onClick={onDelete}
        className="h-7 text-[12px] text-red-600 hover:bg-red-50 hover:text-red-700"
      >
        Delete
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        disabled={busy}
        onClick={onClear}
        className="ml-auto h-7 text-[12px]"
      >
        Clear
      </Button>
    </div>
  )
}
