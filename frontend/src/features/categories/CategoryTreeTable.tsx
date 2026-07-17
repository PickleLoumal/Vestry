import { CategoryTreeTableGroupRail } from '@/components/common/CategoryTreeBranch'
import { cn } from '@/lib/utils'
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
import {
  categoryTreeTableGrid,
  CategoryDraftRow,
  CategoryRow,
  type CategoryTreeTableMode,
} from './CategoryRow'
import { CategorySelectionCheckbox } from './CategorySelectionCheckbox'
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
  /** CSV import confirm uses draft mode: no history columns / view-transactions. */
  mode?: CategoryTreeTableMode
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
  mode = 'ledger',
}: CategoryTreeTableProps) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const [sortKey, setSortKey] = useState<SortKey>('name')
  const [sortDir, setSortDir] = useState<SortDir>('asc')
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }))
  const gridClassName = categoryTreeTableGrid(mode)
  const showHistoryColumns = mode === 'ledger'
  const tableMinWidth = mode === 'import-draft' ? 'min-w-[640px]' : 'min-w-[900px]'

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
  const someSelected = visibleIds.some((id) => selectedIds.has(id))
  const groupSelectionStates = useMemo(() => {
    const states = new Map<string, boolean | 'indeterminate'>()
    for (const node of sortedNodes) {
      const targetIds = [node.id, ...node.children.map((child) => child.id)]
      const selectedCount = targetIds.filter((id) => selectedIds.has(id)).length
      if (selectedCount === 0) states.set(node.id, false)
      else if (selectedCount === targetIds.length) states.set(node.id, true)
      else states.set(node.id, 'indeterminate')
    }
    return states
  }, [selectedIds, sortedNodes])
  const selectedAdjacency = useMemo(() => {
    const adjacency = new Map<string, { above: boolean; below: boolean }>()
    visibleIds.forEach((id, index) => {
      if (!selectedIds.has(id)) return
      adjacency.set(id, {
        above: index > 0 && selectedIds.has(visibleIds[index - 1]),
        below: index < visibleIds.length - 1 && selectedIds.has(visibleIds[index + 1]),
      })
    })
    return adjacency
  }, [selectedIds, visibleIds])

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'))
      return
    }
    setSortKey(key)
    setSortDir('asc')
  }

  const onDragEnd = (event: DragEndEvent) => {
    if (mode === 'import-draft') return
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
    <div className={`${tableMinWidth} overflow-visible bg-white`} data-category-table>
      <div
        className={`grid ${gridClassName} items-center gap-2 py-3 text-[11px] font-medium text-zinc-500`}
      >
        <div className="group/header relative" data-category-name-header>
          <CategorySelectionCheckbox
            checked={allSelected ? true : someSelected ? 'indeterminate' : false}
            onCheckedChange={() => onToggleSelectAll(visibleIds)}
            label="Select all visible categories"
            className={cn(
              'absolute -left-14 top-1/2 -translate-y-1/2 focus-visible:opacity-100',
              someSelected ? 'opacity-100' : 'opacity-0 group-hover/header:opacity-100'
            )}
          />
          <SortHeader label="Name" column="name" />
        </div>
        <span>Description</span>
        <SortHeader label="Transactions" column="transactions" align="right" />
        {showHistoryColumns ? (
          <>
            <SortHeader label="Last applied" column="last_applied" align="right" />
            <SortHeader label="Created" column="created" align="right" />
          </>
        ) : null}
      </div>

      {draft ? (
        <CategoryDraftRow
          mode={draft.mode}
          defaultType={draft.defaultType}
          roots={roots}
          defaultParentId={draft.defaultParentId}
          onCancel={onCancelDraft}
          onCreate={onCreateDraft}
          tableMode={mode}
        />
      ) : null}

      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={visibleIds} strategy={verticalListSortingStrategy}>
          {sortedNodes.map((node) => {
            const isOpen = expanded[node.id] ?? true
            return (
              <CategoryTreeTableGroupRail
                key={node.id}
                gridClassName={gridClassName}
                showRail={node.isGroup && isOpen && node.children.length > 0}
              >
                <CategoryRow
                  item={node}
                  depth={0}
                  isGroup={node.isGroup}
                  expanded={isOpen}
                  onToggleExpand={() => setExpanded((prev) => ({ ...prev, [node.id]: !isOpen }))}
                  selected={selectedIds.has(node.id)}
                  selectionState={groupSelectionStates.get(node.id)}
                  selectedAbove={selectedAdjacency.get(node.id)?.above}
                  selectedBelow={selectedAdjacency.get(node.id)?.below}
                  onToggleSelect={onToggleSelect}
                  roots={roots}
                  focusNameToken={focusNameId === node.id ? focusNameNonce : undefined}
                  mode={mode}
                  onPatch={onPatch}
                  onDelete={onDelete}
                />
                {node.isGroup && isOpen
                  ? node.children.map((child, index) => (
                      <CategoryRow
                        key={child.id}
                        item={child}
                        depth={1}
                        isLast={index === node.children.length - 1}
                        selected={selectedIds.has(child.id)}
                        selectedAbove={selectedAdjacency.get(child.id)?.above}
                        selectedBelow={selectedAdjacency.get(child.id)?.below}
                        onToggleSelect={onToggleSelect}
                        roots={roots}
                        focusNameToken={focusNameId === child.id ? focusNameNonce : undefined}
                        mode={mode}
                        onPatch={onPatch}
                        onDelete={onDelete}
                      />
                    ))
                  : null}
              </CategoryTreeTableGroupRail>
            )
          })}
        </SortableContext>
      </DndContext>
    </div>
  )
}
