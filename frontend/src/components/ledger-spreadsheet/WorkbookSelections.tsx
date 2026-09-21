import {
  VestrySelectionMenuOption,
  VestrySelectionMenuSearchInput,
  VestrySelectionMenuShell,
} from '@/components/ui/vestry-selection-menu'
import { deserializeListOptions } from '@univerjs/sheets'
import type { IPopup } from '@univerjs/ui'
import { type KeyboardEvent, useState } from 'react'

// Only presentation changes: native popup placement, validation and commands remain upstream.
// Contract from sheets-ui/views/dropdown/list-dropdown (0.25.1); component key is public via the registry.
interface CellSelectionProps {
  options: { label: string; value: string }[]
  defaultValue?: string
  multiple?: boolean
  onChange?: (value: string[]) => boolean | Promise<boolean>
  hideFn: () => void
  showSearch?: boolean
}
export function WorkbookCellSelection({
  popup,
}: { popup: IPopup<CellSelectionProps> & { extraProps: CellSelectionProps } }) {
  const { options, defaultValue, multiple, onChange, hideFn, showSearch } = popup.extraProps
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState(() =>
    multiple ? deserializeListOptions(defaultValue ?? '') : [defaultValue ?? '']
  )
  const [error, setError] = useState('')
  const visible = options.filter((option) =>
    option.label.toLocaleLowerCase().includes(search.toLocaleLowerCase())
  )
  async function select(value: string) {
    const next = multiple
      ? options
          .filter((option) =>
            option.value === value ? !selected.includes(value) : selected.includes(option.value)
          )
          .map((option) => option.value)
      : [value]
    try {
      if ((await onChange?.(next)) !== false) {
        setSelected(next)
        hideFn()
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to update this cell.')
    }
  }
  return (
    <VestrySelectionMenuShell
      data-vestry-workbook-selection="cell"
      className="w-64 px-1 pt-1 pb-1"
      style={{ minWidth: (popup.anchorRect?.right ?? 0) - (popup.anchorRect?.left ?? 0) }}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.stopPropagation()
          hideFn()
        } else moveOptionFocus(event)
      }}
    >
      {showSearch && (
        <VestrySelectionMenuSearchInput
          autoFocus
          className="px-2"
          placeholder="Search…"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      )}
      <div className="max-h-64 overflow-y-auto">
        {visible.map((option) => (
          <VestrySelectionMenuOption
            key={option.value}
            label={option.label}
            className="mx-0 w-full px-2"
            selected={selected.includes(option.value)}
            onSelect={() => void select(option.value)}
          />
        ))}
        {!visible.length && <p className="py-2 text-xs text-zinc-400">No results found.</p>}
      </div>
      {error && (
        <p role="alert" className="py-2 text-xs text-red-600">
          {error}
        </p>
      )}
    </VestrySelectionMenuShell>
  )
}

function moveOptionFocus(event: KeyboardEvent<HTMLElement>) {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  const options = Array.from(
    event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')
  )
  if (!options.length) return
  event.preventDefault()
  event.stopPropagation()
  const current = options.indexOf(document.activeElement as HTMLButtonElement)
  const index =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? options.length - 1
        : (current + (event.key === 'ArrowUp' ? -1 : 1) + options.length) % options.length
  options[index].focus()
}
