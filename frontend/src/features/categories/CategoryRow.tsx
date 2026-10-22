import { CategoryIconPreview } from './categoryIcons'
import {
  CategoryTreeChildConnector,
} from '@/components/common/CategoryTreeBranch'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
  VestrySelectionMenuSeparator,
  vestrySelectionMenuOptionClassName,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { ArrowDown01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import {
  CubeIcon,
  Delete02Icon,
  Edit02Icon,
  MoreHorizontalIcon,
  MoveToIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { CategoryIconPicker } from './CategoryIconPicker'
import { CategoryColorPicker } from './CategoryColorPicker'
import { CategoryNameInput } from './CategoryNameInput'
import { CategorySelectionCheckbox } from './CategorySelectionCheckbox'
import {
  defaultColorForName,
  formatCreated,
  formatRelativeApplied,
} from './categoryTree'
import type { CategoryRecord } from './types'

export type CategoryTreeTableMode = 'ledger' | 'import-draft'

export const CATEGORY_TREE_TABLE_GRID =
  'grid-cols-[minmax(280px,1.4fr)_minmax(180px,1.2fr)_80px_110px_88px]'

/** Import confirm omits ledger-only history columns that are always empty. */
export const CATEGORY_TREE_TABLE_GRID_IMPORT_DRAFT =
  'grid-cols-[minmax(280px,1.4fr)_minmax(180px,1.2fr)_80px]'

export function categoryTreeTableGrid(mode: CategoryTreeTableMode = 'ledger'): string {
  return mode === 'import-draft'
    ? CATEGORY_TREE_TABLE_GRID_IMPORT_DRAFT
    : CATEGORY_TREE_TABLE_GRID
}

type CategoryRowProps = {
  item: CategoryRecord
  depth: 0 | 1
  isGroup?: boolean
  expanded?: boolean
  onToggleExpand?: () => void
  isLast?: boolean
  selected: boolean
  selectionState?: boolean | 'indeterminate'
  selectedAbove?: boolean
  selectedBelow?: boolean
  onToggleSelect: (id: string) => void
  roots: CategoryRecord[]
  focusNameToken?: number
  mode?: CategoryTreeTableMode
  onPatch: (
    id: string,
    patch: {
      name?: string
      notes?: string | null
      color?: string | null
      icon_key?: string | null
      parent_id?: string | null
    }
  ) => Promise<void>
  onDelete: (item: CategoryRecord) => void
}

export function CategoryRow({
  item,
  depth,
  isGroup = false,
  expanded = true,
  onToggleExpand,
  isLast = false,
  selected,
  selectionState = selected,
  selectedAbove = false,
  selectedBelow = false,
  onToggleSelect,
  roots,
  focusNameToken,
  mode = 'ledger',
  onPatch,
  onDelete,
}: CategoryRowProps) {
  const navigate = useNavigate()
  const showHistoryColumns = mode === 'ledger'
  const showViewTransactions = mode === 'ledger'
  const gridClassName = categoryTreeTableGrid(mode)
  const nameRef = useRef<HTMLInputElement>(null)
  const [name, setName] = useState(item.name)
  const [notes, setNotes] = useState(item.notes ?? '')
  const [actionsOpen, setActionsOpen] = useState(false)
  const [groupsOpen, setGroupsOpen] = useState(false)
  const color = item.color || defaultColorForName(item.name)

  useEffect(() => {
    setName(item.name)
    setNotes(item.notes ?? '')
  }, [item.name, item.notes])

  useEffect(() => {
    if (focusNameToken == null) return
    nameRef.current?.focus()
    nameRef.current?.select()
  }, [focusNameToken])

  const commitName = async () => {
    const next = name.trim()
    if (!next || next === item.name) {
      setName(item.name)
      return
    }
    await onPatch(item.id, { name: next })
  }

  const commitNotes = async () => {
    const next = notes.trim()
    const prev = (item.notes ?? '').trim()
    if (next === prev) return
    await onPatch(item.id, { notes: next || null })
  }

  return (
    <div
      data-category-row
      className={cn(
        'group relative isolate grid h-11 items-center gap-2 rounded-[10px] py-2 text-[13px]',
        gridClassName
      )}
    >
      <span
        aria-hidden
        data-category-row-background
        className={cn(
          'pointer-events-none absolute inset-y-0 -left-[72px] -right-16 z-0 transition-colors',
          selected
            ? [
                'bg-muted group-hover:bg-muted',
                selectedAbove ? 'rounded-t-none' : 'rounded-t-[10px]',
                selectedBelow ? 'rounded-b-none' : 'rounded-b-[10px]',
              ]
            : 'rounded-[10px] group-hover:bg-muted/80'
        )}
      />

      <div className="relative z-[1] min-w-0" data-category-name-cell>
        <CategorySelectionCheckbox
          checked={selectionState}
          onCheckedChange={() => onToggleSelect(item.id)}
          label={`Select ${item.name}`}
          className={cn(
            'absolute -left-14 top-1/2 z-[3] -translate-y-1/2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100',
            selectionState !== false && 'opacity-100'
          )}
        />

        <div
          className={cn(
            'relative z-[2] flex min-w-0 items-center gap-2',
            depth === 1 && 'pl-[26px]'
          )}
          data-category-depth={depth}
          data-category-last={isLast || undefined}
        >
          {depth === 1 ? (
            <CategoryTreeChildConnector
              isLast={isLast}
              showEndMask={false}
              connectorClassName="left-[7.5px] top-1/2 h-3 w-2 -translate-y-full rounded-bl-[8px]"
            />
          ) : null}
          {isGroup ? (
            <button
              type="button"
              onClick={onToggleExpand}
              className="absolute -left-8 top-1/2 flex size-5 -translate-y-1/2 items-center justify-center text-muted-foreground"
              aria-label={expanded ? 'Collapse group' : 'Expand group'}
              data-category-expand-control
            >
              <HugeiconsIcon
                icon={ArrowDown01Icon}
                size={12}
                strokeWidth={1.75}
                className={cn(
                  'transition-transform duration-150',
                  !expanded && '-rotate-90'
                )}
              />
            </button>
          ) : null}

          {mode === 'import-draft' ? (
            <CategoryColorPicker value={color} group={isGroup} onChange={(nextColor) => void onPatch(item.id, { color: nextColor })} />
          ) : (
            <CategoryIconPicker value={item.icon_key} name={item.name} color={color} onColorChange={(nextColor) => void onPatch(item.id, { color: nextColor })} onChange={(icon_key) => void onPatch(item.id, { icon_key })} />
          )}

          <CategoryNameInput
            ref={nameRef}
            data-category-name-input
            className="min-w-[2ch] max-w-full flex-none [field-sizing:content]"
            value={name}
            onChange={(event) => setName(event.target.value)}
            onBlur={() => void commitName()}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                void commitName()
                nameRef.current?.blur()
              }
              if (event.key === 'Escape') {
                setName(item.name)
                nameRef.current?.blur()
              }
            }}
          />
        </div>
      </div>

      <input
        value={notes}
        onChange={(event) => setNotes(event.target.value)}
        onBlur={() => void commitNotes()}
        placeholder="Add label description..."
        className="relative z-[1] min-w-0 bg-transparent text-[13px] text-muted-foreground outline-none transition-colors placeholder:text-transparent group-hover:placeholder:text-disabled focus:placeholder:text-disabled"
      />

      <div className="relative z-[1] text-right tabular-nums text-secondary-text">
        {item.transaction_count ?? 0}
      </div>
      {showHistoryColumns ? (
        <>
          <div className="relative z-[1] text-right text-muted-foreground">
            {formatRelativeApplied(item.last_applied_at)}
          </div>
          <div className="relative z-[1] text-right text-muted-foreground">
            {formatCreated(item.created_at)}
          </div>
        </>
      ) : null}

      <Popover open={actionsOpen} onOpenChange={setActionsOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="absolute -right-12 top-1/2 z-[1] size-7 -translate-y-1/2 rounded-none bg-transparent text-subtle opacity-0 hover:bg-transparent hover:text-strong aria-expanded:bg-transparent aria-expanded:text-strong data-[state=open]:bg-transparent data-[state=open]:text-strong data-[state=open]:opacity-100 group-hover:opacity-100"
            aria-label={`Actions for ${item.name}`}
          >
            <HugeiconsIcon icon={MoreHorizontalIcon} size={14} strokeWidth={1.7} />
          </Button>
        </PopoverTrigger>
        <VestrySelectionMenuContent
          align="end"
          className="w-56 pt-1 pb-1"
          data-category-row-menu
        >
          <VestrySelectionMenuOption
            label="Edit label name"
            selected={false}
            aria-pressed={undefined}
            showCheck={false}
            value="E"
            icon={<HugeiconsIcon icon={Edit02Icon} size={15} strokeWidth={1.7} className="text-muted-foreground" />}
            onSelect={() => {
              setActionsOpen(false)
              window.setTimeout(() => {
                nameRef.current?.focus()
                nameRef.current?.select()
              }, 0)
            }}
          />
          <Popover open={groupsOpen} onOpenChange={setGroupsOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                className={cn(
                  vestrySelectionMenuOptionClassName,
                  'h-8 hover:bg-muted/90 data-[state=open]:bg-muted/90'
                )}
              >
                <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
                  <HugeiconsIcon icon={MoveToIcon} size={15} strokeWidth={1.7} className="text-muted-foreground" />
                </span>
                <span className="min-w-0 flex-1 truncate">Change group</span>
                <HugeiconsIcon
                  icon={ArrowRight01Icon}
                  size={14}
                  strokeWidth={1.75}
                  className="shrink-0 text-subtle"
                  aria-hidden
                />
              </button>
            </PopoverTrigger>
            <VestrySelectionMenuContent
              side="left"
              align="start"
              className="max-h-64 w-52 overflow-y-auto pt-1 pb-1"
              data-category-group-menu
            >
              <VestrySelectionMenuOption
                label="No group"
                selected={!item.parent_id}
                onSelect={() => {
                  setGroupsOpen(false)
                  setActionsOpen(false)
                  void onPatch(item.id, { parent_id: null })
                }}
              />
              {roots
                .filter((root) => root.id !== item.id && root.type === item.type && !root.parent_id)
                .map((root) => (
                  <VestrySelectionMenuOption
                    key={root.id}
                    label={root.name}
                    icon={<CategoryIconPreview iconKey={root.icon_key} name={root.name} color={root.color} size={20} />}
                    selected={item.parent_id === root.id}
                    onSelect={() => {
                      setGroupsOpen(false)
                      setActionsOpen(false)
                      void onPatch(item.id, { parent_id: root.id })
                    }}
                  />
                ))}
            </VestrySelectionMenuContent>
          </Popover>

          {showViewTransactions ? (
            <>
              <VestrySelectionMenuSeparator />
              <VestrySelectionMenuOption
                label="View transactions"
                selected={false}
                aria-pressed={undefined}
                showCheck={false}
                icon={<HugeiconsIcon icon={CubeIcon} size={15} strokeWidth={1.7} className="text-muted-foreground" />}
                onSelect={() => {
                  setActionsOpen(false)
                  navigate(`/transactions?category=${encodeURIComponent(item.id)}`)
                }}
              />
            </>
          ) : null}

          <VestrySelectionMenuSeparator />
          <VestrySelectionMenuOption
            label="Delete"
            selected={false}
            aria-pressed={undefined}
            showCheck={false}
            className="text-red-ink hover:bg-red-soft"
            icon={<HugeiconsIcon icon={Delete02Icon} size={15} strokeWidth={1.7} />}
            onSelect={() => {
              setActionsOpen(false)
              onDelete(item)
            }}
          />
        </VestrySelectionMenuContent>
      </Popover>
    </div>
  )
}
