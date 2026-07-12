import { Button } from '@/components/ui/Button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import { useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  ArrowDown01Icon,
  ArrowRight01Icon,
  DragDropVerticalIcon,
  MoreHorizontalIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  CATEGORY_COLORS,
  defaultColorForName,
  formatCreated,
  formatRelativeApplied,
} from './categoryTree'
import type { CategoryRecord, CategoryType } from './types'

type CategoryRowProps = {
  item: CategoryRecord
  depth: 0 | 1
  isGroup?: boolean
  expanded?: boolean
  onToggleExpand?: () => void
  selected: boolean
  onToggleSelect: (id: string) => void
  roots: CategoryRecord[]
  focusNameToken?: number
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
  selected,
  onToggleSelect,
  roots,
  focusNameToken,
  onPatch,
  onDelete,
}: CategoryRowProps) {
  const navigate = useNavigate()
  const nameRef = useRef<HTMLInputElement>(null)
  const [name, setName] = useState(item.name)
  const [notes, setNotes] = useState(item.notes ?? '')
  const color = item.color || defaultColorForName(item.name)
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: item.id,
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

  return (
    <div
      ref={setNodeRef}
      style={style}
      className={cn(
        'group grid grid-cols-[28px_28px_minmax(180px,1.4fr)_minmax(160px,1.2fr)_72px_110px_88px_36px] items-center gap-2 border-b border-zinc-100 px-2 py-2 text-[13px]',
        'hover:bg-zinc-50/80',
        selected && 'bg-zinc-50',
        isDragging && 'z-20 bg-white opacity-90 shadow-sm'
      )}
    >
      <input
        type="checkbox"
        checked={selected}
        onChange={() => onToggleSelect(item.id)}
        className="mx-auto size-3.5 rounded border-zinc-300"
        aria-label={`Select ${item.name}`}
      />

      <button
        type="button"
        className="flex size-7 cursor-grab items-center justify-center text-zinc-300 active:cursor-grabbing group-hover:text-zinc-500"
        aria-label={`Drag ${item.name}`}
        {...attributes}
        {...listeners}
      >
        <HugeiconsIcon icon={DragDropVerticalIcon} size={14} strokeWidth={1.7} />
      </button>

      <div className={cn('flex min-w-0 items-center gap-2', depth === 1 && 'pl-5')}>
        {depth === 1 ? (
          <span
            className="mr-1 inline-block h-4 w-3 border-b border-l border-zinc-200"
            aria-hidden
          />
        ) : null}
        {isGroup ? (
          <button
            type="button"
            onClick={onToggleExpand}
            className="flex size-5 items-center justify-center rounded text-zinc-500 hover:bg-zinc-100"
            aria-label={expanded ? 'Collapse group' : 'Expand group'}
          >
            <HugeiconsIcon
              icon={expanded ? ArrowDown01Icon : ArrowRight01Icon}
              size={12}
              strokeWidth={1.8}
            />
          </button>
        ) : (
          <span className="size-5" />
        )}

        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              className="size-2.5 shrink-0 rounded-full"
              style={{ backgroundColor: color }}
              aria-label="Change color"
            />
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
          className="min-w-0 flex-1 bg-transparent text-[13px] font-medium text-zinc-900 outline-none"
        />
        {item.type === 'income' || item.type === 'expense' ? (
          <span className="hidden shrink-0 rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] capitalize text-zinc-500 sm:inline">
            {item.type}
          </span>
        ) : null}
      </div>

      <input
        value={notes}
        onChange={(event) => setNotes(event.target.value)}
        onBlur={() => void commitNotes()}
        placeholder="Add label description..."
        className="min-w-0 bg-transparent text-[13px] text-zinc-500 outline-none placeholder:text-zinc-300"
      />

      <div className="text-right tabular-nums text-zinc-600">{item.transaction_count ?? 0}</div>
      <div className="text-right text-zinc-500">{formatRelativeApplied(item.last_applied_at)}</div>
      <div className="text-right text-zinc-500">{formatCreated(item.created_at)}</div>

      <Popover>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-7 text-zinc-400 opacity-0 group-hover:opacity-100"
            aria-label={`Actions for ${item.name}`}
          >
            <HugeiconsIcon icon={MoreHorizontalIcon} size={14} strokeWidth={1.7} />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="end" className="w-48 rounded-xl p-1.5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="w-full justify-between rounded-lg text-[12px]"
            onClick={() => nameRef.current?.focus()}
          >
            Edit name
            <span className="text-zinc-400">E</span>
          </Button>
          <div className="px-2 py-1.5">
            <p className="mb-1 text-[10px] font-medium uppercase tracking-wide text-zinc-400">
              Change group
            </p>
            <select
              className="h-7 w-full rounded-md border border-zinc-200 bg-white px-2 text-[12px]"
              value={item.parent_id ?? ''}
              onChange={(event) => {
                const value = event.target.value
                void onPatch(item.id, { parent_id: value ? value : null })
              }}
            >
              <option value="">No group</option>
              {roots
                .filter((root) => root.id !== item.id && root.type === item.type && !root.parent_id)
                .map((root) => (
                  <option key={root.id} value={root.id}>
                    {root.name}
                  </option>
                ))}
            </select>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="w-full justify-start rounded-lg text-[12px]"
            onClick={() => navigate(`/transactions?category=${encodeURIComponent(item.id)}`)}
          >
            View transactions
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="w-full justify-start rounded-lg text-[12px] text-red-600 hover:bg-red-50 hover:text-red-700"
            onClick={() => onDelete(item)}
          >
            Delete
          </Button>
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
    <div className="grid grid-cols-[28px_28px_minmax(180px,1.4fr)_minmax(160px,1.2fr)_72px_110px_88px_36px] items-center gap-2 border-b border-zinc-100 bg-zinc-50/70 px-2 py-2">
      <span />
      <span />
      <div className={cn('flex min-w-0 items-center gap-2', mode === 'label' && 'pl-8')}>
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              className="size-2.5 shrink-0 rounded-full"
              style={{ backgroundColor: color }}
              aria-label="Pick color"
            />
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
      <div />
      <div className="flex justify-end gap-1">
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
      <div />
    </div>
  )
}
