import {
  CategoryTreeChildConnector,
  CategoryTreeMarker,
} from '@/components/common/CategoryTreeBranch'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import { useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { ArrowDown01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import {
  CubeIcon,
  Delete02Icon,
  Edit02Icon,
  MoreHorizontalIcon,
  MoveToIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type PointerEvent as ReactPointerEvent, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CategorySelectionCheckbox } from './CategorySelectionCheckbox'
import {
  CATEGORY_COLORS,
  defaultColorForName,
  formatCreated,
  formatRelativeApplied,
} from './categoryTree'
import type { CategoryRecord, CategoryType } from './types'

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
  const dragEnabled = mode === 'ledger'
  const gridClassName = categoryTreeTableGrid(mode)
  const nameRef = useRef<HTMLInputElement>(null)
  const [name, setName] = useState(item.name)
  const [notes, setNotes] = useState(item.notes ?? '')
  const [actionsOpen, setActionsOpen] = useState(false)
  const [groupsOpen, setGroupsOpen] = useState(false)
  const color = item.color || defaultColorForName(item.name)
  const { listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: item.id,
    disabled: !dragEnabled,
  })

  useEffect(() => {
    setName(item.name)
    setNotes(item.notes ?? '')
  }, [item.name, item.notes])

  useEffect(() => {
    if (focusNameToken == null) return
    nameRef.current?.focus()
    nameRef.current?.select()
  }, [focusNameToken])

  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
  }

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

  const handleRowPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragEnabled) return
    const target = event.target
    if (!(target instanceof Element)) return
    if (target.closest('a, button, input, select, textarea')) return
    listeners?.onPointerDown?.(event)
  }

  return (
    <div
      ref={dragEnabled ? setNodeRef : undefined}
      style={dragEnabled ? style : undefined}
      onPointerDown={dragEnabled ? handleRowPointerDown : undefined}
      data-category-row
      className={cn(
        'group relative isolate grid h-11 items-center gap-2 rounded-[10px] py-2 text-[13px]',
        gridClassName,
        dragEnabled && isDragging && 'z-20 opacity-90 shadow-sm'
      )}
    >
      <span
        aria-hidden
        data-category-row-background
        className={cn(
          'pointer-events-auto absolute inset-y-0 -left-[72px] -right-16 z-0 cursor-default transition-colors',
          selected
            ? [
                'bg-zinc-100 group-hover:bg-zinc-100',
                selectedAbove ? 'rounded-t-none' : 'rounded-t-[10px]',
                selectedBelow ? 'rounded-b-none' : 'rounded-b-[10px]',
              ]
            : 'rounded-[10px] group-hover:bg-zinc-100/80',
          isDragging && 'bg-white'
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
              className="absolute -left-8 top-1/2 flex size-5 -translate-y-1/2 items-center justify-center text-zinc-500"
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

          <Popover>
            <PopoverTrigger asChild>
              <button
                type="button"
                className="mr-1.5 flex size-4 shrink-0 items-center justify-center rounded-sm bg-transparent transition-[background-color,box-shadow] duration-150 ease-out hover:bg-white hover:shadow-[0_0_0_1px_rgba(0,0,0,0.06)] focus-visible:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400"
                aria-label="Change color"
              >
                <CategoryTreeMarker color={color} group={isGroup} />
              </button>
            </PopoverTrigger>
            <PopoverContent align="start" className="w-auto rounded-xl p-2">
              <div className="grid grid-cols-5 gap-1.5">
                {CATEGORY_COLORS.map((swatch) => (
                  <button
                    key={swatch}
                    type="button"
                    className={cn(
                      'size-5 rounded-full border border-black/5',
                      color === swatch && 'ring-2 ring-zinc-900 ring-offset-1'
                    )}
                    style={{ backgroundColor: swatch }}
                    onClick={() => void onPatch(item.id, { color: swatch })}
                    aria-label={`Set color ${swatch}`}
                  />
                ))}
              </div>
            </PopoverContent>
          </Popover>

          <input
            ref={nameRef}
            data-category-name-input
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
            className="-ml-1.5 box-border h-6 w-32 max-w-full rounded-md bg-transparent px-1.5 text-[13px] leading-5 font-medium text-zinc-900 outline-none transition-[background-color,box-shadow] duration-150 ease-out hover:bg-white hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.06)] focus:bg-white focus:shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_0_0_3px_rgba(0,0,0,0.05)]"
          />
        </div>
      </div>

      <input
        value={notes}
        onChange={(event) => setNotes(event.target.value)}
        onBlur={() => void commitNotes()}
        placeholder="Add label description..."
        className="relative z-[1] min-w-0 bg-transparent text-[13px] text-zinc-500 outline-none transition-colors placeholder:text-transparent group-hover:placeholder:text-zinc-300 focus:placeholder:text-zinc-300"
      />

      <div className="relative z-[1] text-right tabular-nums text-zinc-600">
        {item.transaction_count ?? 0}
      </div>
      {showHistoryColumns ? (
        <>
          <div className="relative z-[1] text-right text-zinc-500">
            {formatRelativeApplied(item.last_applied_at)}
          </div>
          <div className="relative z-[1] text-right text-zinc-500">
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
            className="absolute -right-12 top-1/2 z-[1] size-7 -translate-y-1/2 rounded-none bg-transparent text-zinc-400 opacity-0 hover:bg-transparent hover:text-zinc-800 aria-expanded:bg-transparent aria-expanded:text-zinc-800 data-[state=open]:bg-transparent data-[state=open]:text-zinc-800 data-[state=open]:opacity-100 group-hover:opacity-100"
            aria-label={`Actions for ${item.name}`}
          >
            <HugeiconsIcon icon={MoreHorizontalIcon} size={14} strokeWidth={1.7} />
          </Button>
        </PopoverTrigger>
        <PopoverContent
          align="end"
          sideOffset={8}
          className="w-56 rounded-2xl border-zinc-200 bg-white p-1.5 shadow-[0_14px_40px_-14px_rgba(0,0,0,0.32)]"
          data-category-row-menu
        >
          <div className="space-y-0.5">
            <button
              type="button"
              className="flex h-9 w-full items-center gap-2.5 rounded-[10px] px-2.5 text-left text-[13px] text-zinc-700 transition-colors hover:bg-zinc-50"
              onClick={() => {
                setActionsOpen(false)
                window.setTimeout(() => {
                  nameRef.current?.focus()
                  nameRef.current?.select()
                }, 0)
              }}
            >
              <HugeiconsIcon
                icon={Edit02Icon}
                size={15}
                strokeWidth={1.7}
                className="text-zinc-500"
                aria-hidden
              />
              <span className="min-w-0 flex-1">Edit label name</span>
              <span className="text-[12px] text-zinc-400">E</span>
            </button>

            <Popover open={groupsOpen} onOpenChange={setGroupsOpen}>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  className="flex h-9 w-full items-center gap-2.5 rounded-[10px] px-2.5 text-left text-[13px] text-zinc-700 transition-colors hover:bg-zinc-50 data-[state=open]:bg-zinc-50"
                >
                  <HugeiconsIcon
                    icon={MoveToIcon}
                    size={15}
                    strokeWidth={1.7}
                    className="text-zinc-500"
                    aria-hidden
                  />
                  <span className="min-w-0 flex-1">Change group</span>
                  <HugeiconsIcon
                    icon={ArrowRight01Icon}
                    size={10}
                    strokeWidth={1.75}
                    fill="currentColor"
                    className="text-zinc-400"
                    aria-hidden
                  />
                </button>
              </PopoverTrigger>
              <PopoverContent
                side="left"
                align="start"
                sideOffset={8}
                className="max-h-64 w-52 overflow-y-auto rounded-2xl border-zinc-200 bg-white p-1.5 shadow-[0_14px_40px_-14px_rgba(0,0,0,0.32)]"
                data-category-group-menu
              >
                <button
                  type="button"
                  className="flex h-9 w-full items-center rounded-[10px] px-2.5 text-left text-[13px] text-zinc-700 transition-colors hover:bg-zinc-50"
                  onClick={() => {
                    setGroupsOpen(false)
                    setActionsOpen(false)
                    void onPatch(item.id, { parent_id: null })
                  }}
                >
                  No group
                </button>
                {roots
                  .filter(
                    (root) => root.id !== item.id && root.type === item.type && !root.parent_id
                  )
                  .map((root) => (
                    <button
                      key={root.id}
                      type="button"
                      className="flex h-9 w-full items-center rounded-[10px] px-2.5 text-left text-[13px] text-zinc-700 transition-colors hover:bg-zinc-50"
                      onClick={() => {
                        setGroupsOpen(false)
                        setActionsOpen(false)
                        void onPatch(item.id, { parent_id: root.id })
                      }}
                    >
                      <span className="min-w-0 flex-1 truncate">{root.name}</span>
                    </button>
                  ))}
              </PopoverContent>
            </Popover>
          </div>

          {showViewTransactions ? (
            <>
              <div className="my-1 border-t border-zinc-100" />
              <button
                type="button"
                className="flex h-10 w-full items-center gap-2.5 rounded-[10px] px-2.5 text-left text-[13px] text-zinc-700 transition-colors hover:bg-zinc-50"
                onClick={() => {
                  setActionsOpen(false)
                  navigate(`/transactions?category=${encodeURIComponent(item.id)}`)
                }}
              >
                <HugeiconsIcon
                  icon={CubeIcon}
                  size={15}
                  strokeWidth={1.7}
                  className="text-zinc-500"
                  aria-hidden
                />
                View transactions
              </button>
            </>
          ) : null}

          <div className="my-1 border-t border-zinc-100" />

          <button
            type="button"
            className="flex h-10 w-full items-center gap-2.5 rounded-[10px] px-2.5 text-left text-[13px] text-red-600 transition-colors hover:bg-red-50"
            onClick={() => {
              setActionsOpen(false)
              onDelete(item)
            }}
          >
            <HugeiconsIcon icon={Delete02Icon} size={15} strokeWidth={1.7} aria-hidden />
            Delete
          </button>
        </PopoverContent>
      </Popover>
    </div>
  )
}

export function CategoryDraftRow({
  mode,
  defaultType,
  roots,
  defaultParentId,
  onCancel,
  onCreate,
  tableMode = 'ledger',
}: {
  mode: 'group' | 'label'
  defaultType: CategoryType
  roots: CategoryRecord[]
  defaultParentId?: string | null
  onCancel: () => void
  onCreate: (input: {
    name: string
    notes: string
    color: string
    category_type: CategoryType
    parent_id: string | null
  }) => Promise<void>
  tableMode?: CategoryTreeTableMode
}) {
  const [name, setName] = useState('')
  const [notes, setNotes] = useState('')
  const [categoryType, setCategoryType] = useState<CategoryType>(defaultType)
  const [parentId, setParentId] = useState<string>(defaultParentId ?? '')
  const [color, setColor] = useState(CATEGORY_COLORS[0])
  const [saving, setSaving] = useState(false)
  const nameRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    nameRef.current?.focus()
  }, [])

  const sameTypeRoots = roots.filter((root) => !root.parent_id && root.type === categoryType)

  const submit = async () => {
    const trimmed = name.trim()
    if (!trimmed || saving) return
    if (mode === 'label' && !parentId) return
    setSaving(true)
    try {
      await onCreate({
        name: trimmed,
        notes: notes.trim(),
        color,
        category_type: categoryType,
        parent_id: mode === 'label' ? parentId : null,
      })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      className={cn(
        'relative grid min-h-11 items-center gap-2 rounded-[10px] border-b border-zinc-100 bg-zinc-50/70 py-2',
        categoryTreeTableGrid(tableMode)
      )}
    >
      <div className={cn('flex min-w-0 items-center gap-2', mode === 'label' && 'pl-[26px]')}>
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              className="mr-1.5 flex size-4 shrink-0 items-center justify-center rounded-sm"
              aria-label="Pick color"
            >
              <CategoryTreeMarker color={color} group={mode === 'group'} />
            </button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-auto rounded-xl p-2">
            <div className="grid grid-cols-5 gap-1.5">
              {CATEGORY_COLORS.map((swatch) => (
                <button
                  key={swatch}
                  type="button"
                  className="size-5 rounded-full border border-black/5"
                  style={{ backgroundColor: swatch }}
                  onClick={() => setColor(swatch)}
                />
              ))}
            </div>
          </PopoverContent>
        </Popover>
        <input
          ref={nameRef}
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder={mode === 'group' ? 'Group name' : 'Label name'}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              void submit()
            }
            if (event.key === 'Escape') onCancel()
          }}
          className="min-w-0 flex-1 rounded-md border border-zinc-200 bg-white px-2 py-1 text-[13px] font-medium text-zinc-900 outline-none focus:border-zinc-400"
        />
        {mode === 'group' ? (
          <select
            value={categoryType}
            onChange={(event) => setCategoryType(event.target.value as CategoryType)}
            className="h-7 rounded-md border border-zinc-200 bg-white px-1.5 text-[11px]"
          >
            <option value="expense">Expense</option>
            <option value="income">Income</option>
          </select>
        ) : (
          <select
            value={parentId}
            onChange={(event) => setParentId(event.target.value)}
            className="h-7 max-w-[140px] rounded-md border border-zinc-200 bg-white px-1.5 text-[11px]"
          >
            <option value="">Select group…</option>
            {sameTypeRoots.map((root) => (
              <option key={root.id} value={root.id}>
                {root.name}
              </option>
            ))}
          </select>
        )}
      </div>
      <input
        value={notes}
        onChange={(event) => setNotes(event.target.value)}
        placeholder="Add label description..."
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            event.preventDefault()
            void submit()
          }
          if (event.key === 'Escape') onCancel()
        }}
        className="min-w-0 rounded-md border border-transparent bg-transparent px-1 text-[13px] text-zinc-500 outline-none placeholder:text-zinc-300 focus:border-zinc-200 focus:bg-white"
      />
      <div />
      {tableMode === 'ledger' ? (
        <>
          <div />
          <div />
        </>
      ) : null}
      <div className="absolute -right-12 top-1/2 flex -translate-y-1/2 justify-end gap-1">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 text-[11px]"
          onClick={onCancel}
        >
          Esc
        </Button>
      </div>
    </div>
  )
}
