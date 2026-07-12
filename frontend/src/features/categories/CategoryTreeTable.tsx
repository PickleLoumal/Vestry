import {
  DndContext,
  type DragEndEvent,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
} from '@dnd-kit/core'
import { SortableContext, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { useMemo, useState } from 'react'
import { CategoryDraftRow, CategoryRow } from './CategoryRow'
import type { CategoryRecord, CategoryTreeNode, CategoryType } from './types'

type SortKey = 'name' | 'transactions' | 'last_applied' | 'created'
type SortDir = 'asc' | 'desc'

type CategoryTreeTableProps = {
  nodes: CategoryTreeNode[]
  selectedIds: Set<string>
  onToggleSelect: (id: string) => void
  onToggleSelectAll: (ids: string[]) => void
  onPatch: CategoryRowPropsOnPatch
  onDelete: (item: CategoryRecord) => void
  onReorder: (activeId: string, overId: string) => void
  draft: null | {
    mode: 'group' | 'label'
    defaultType: CategoryType
    defaultParentId?: string | null
  }
  roots: CategoryRecord[]
  onCancelDraft: () => void
  onCreateDraft: (input: {
    name: string
    notes: string
    color: string
    category_type: CategoryType
    parent_id: string | null
  }) => Promise<void>
  focusNameId?: string | null
  focusNameNonce?: number
}

type CategoryRowPropsOnPatch = (
  id: string,
  patch: {
    name?: string
    notes?: string | null
    color?: string | null
    parent_id?: string | null
  }
) => Promise<void>

function compareNullableDate(a?: string | null, b?: string | null): number {
  const av = a ? Date.parse(a) : 0
  const bv = b ? Date.parse(b) : 0
  return av - bv
}

export function CategoryTreeTable({
  nodes,
  selectedIds,
  onToggleSelect,
  onToggleSelectAll,
  onPatch,
  onDelete,
  onReorder,
  draft,
  roots,
  onCancelDraft,
  onCreateDraft,
  focusNameId,
  focusNameNonce,
}: CategoryTreeTableProps) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const [sortKey, setSortKey] = useState<SortKey>('name')
  const [sortDir, setSortDir] = useState<SortDir>('asc')
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }))

  const sortedNodes = useMemo(() => {
    const copy = nodes.map((node) => ({
      ...node,
      children: [...node.children],
    }))
    const dir = sortDir === 'asc' ? 1 : -1
    const sortItems = (a: CategoryRecord, b: CategoryRecord) => {
      if (sortKey === 'name') return a.name.localeCompare(b.name) * dir
      if (sortKey === 'transactions')
        return ((a.transaction_count ?? 0) - (b.transaction_count ?? 0)) * dir
      if (sortKey === 'last_applied')
        return compareNullableDate(a.last_applied_at, b.last_applied_at) * dir
      return compareNullableDate(a.created_at, b.created_at) * dir
    }
    copy.sort(sortItems)
    for (const node of copy) node.children.sort(sortItems)
    return copy
  }, [nodes, sortDir, sortKey])

  const visibleIds = useMemo(() => {
    const ids: string[] = []
    for (const node of sortedNodes) {
      ids.push(node.id)
      const isOpen = expanded[node.id] ?? true
      if (node.isGroup && isOpen) {
        for (const child of node.children) ids.push(child.id)
      }
    }
    return ids
  }, [expanded, sortedNodes])

  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedIds.has(id))

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'))
      return
    }
    setSortKey(key)
    setSortDir('asc')
  }

  const onDragEnd = (event: DragEndEvent) => {
    const { active, over } = event
    if (!over || active.id === over.id) return
    onReorder(String(active.id), String(over.id))
  }

  const SortHeader = ({
    label,
    column,
    align = 'left',
  }: {
    label: string
    column: SortKey
    align?: 'left' | 'right'
  }) => (
    <button
      type="button"
      onClick={() => toggleSort(column)}
      className={
        align === 'right' ? 'ml-auto flex items-center gap-1 text-right' : 'flex items-center gap-1'
      }
    >
      {label}
      {sortKey === column ? (sortDir === 'asc' ? ' ↑' : ' ↓') : null}
    </button>
  )

  if (sortedNodes.length === 0 && !draft) {
    return (
      <div className="rounded-xl border border-dashed border-zinc-200 px-6 py-16 text-center">
        <p className="text-[14px] font-medium text-zinc-800">No categories yet</p>
        <p className="mt-1 text-[13px] text-zinc-500">
          Create a group, then add labels underneath it.
        </p>
      </div>
    )
  }

  return (
    <div className="overflow-hidden rounded-xl border border-zinc-200 bg-white">
      <div className="grid grid-cols-[28px_28px_minmax(180px,1.4fr)_minmax(160px,1.2fr)_72px_110px_88px_36px] items-center gap-2 border-b border-zinc-200 bg-zinc-50/80 px-2 py-2 text-[11px] font-medium text-zinc-500">
        <input
          type="checkbox"
          checked={allSelected}
          onChange={() => onToggleSelectAll(visibleIds)}
          className="mx-auto size-3.5 rounded border-zinc-300"
          aria-label="Select all visible categories"
        />
        <span />
        <SortHeader label="Name" column="name" />
        <span>Description</span>
        <SortHeader label="Issues" column="transactions" align="right" />
        <SortHeader label="Last applied" column="last_applied" align="right" />
        <SortHeader label="Created" column="created" align="right" />
        <span />
      </div>

      {draft ? (
        <CategoryDraftRow
          mode={draft.mode}
          defaultType={draft.defaultType}
          roots={roots}
          defaultParentId={draft.defaultParentId}
          onCancel={onCancelDraft}
          onCreate={onCreateDraft}
        />
      ) : null}

      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={visibleIds} strategy={verticalListSortingStrategy}>
          {sortedNodes.map((node) => {
            const isOpen = expanded[node.id] ?? true
            return (
              <div key={node.id}>
                <CategoryRow
                  item={node}
                  depth={0}
                  isGroup={node.isGroup}
                  expanded={isOpen}
                  onToggleExpand={() => setExpanded((prev) => ({ ...prev, [node.id]: !isOpen }))}
                  selected={selectedIds.has(node.id)}
                  onToggleSelect={onToggleSelect}
                  roots={roots}
                  focusNameToken={focusNameId === node.id ? focusNameNonce : undefined}
                  onPatch={onPatch}
                  onDelete={onDelete}
                />
                {node.isGroup && isOpen
                  ? node.children.map((child) => (
                      <CategoryRow
                        key={child.id}
                        item={child}
                        depth={1}
                        selected={selectedIds.has(child.id)}
                        onToggleSelect={onToggleSelect}
                        roots={roots}
                        focusNameToken={focusNameId === child.id ? focusNameNonce : undefined}
                        onPatch={onPatch}
                        onDelete={onDelete}
                      />
                    ))
                  : null}
              </div>
            )
          })}
        </SortableContext>
      </DndContext>
    </div>
  )
}
