import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Button } from '@/components/ui/Button'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { CategoriesToolbar } from '@/features/categories/CategoriesToolbar'
import { CategoryBulkBar } from '@/features/categories/CategoryBulkBar'
import { CategoryTreeTable } from '@/features/categories/CategoryTreeTable'
import {
  buildCategoryTree,
  filterCategoryTree,
  toggleCategoryTreeSelection,
} from '@/features/categories/categoryTree'
import {
  useBulkDeleteCategories,
  useCategories,
  useCreateCategory,
  useDeleteCategory,
  useReorderCategories,
  useUpdateCategory,
} from '@/features/categories/hooks'
import type { CategoryRecord, CategoryType } from '@/features/categories/types'
import { useListLedgersLedgersGet } from '@/shared/api'
import type { LedgerResponse } from '@/shared/api'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

function getLedgerCreatedAtMs(createdAt: string | null | undefined): number {
  const timestamp = Date.parse(createdAt ?? '')
  return Number.isNaN(timestamp) ? Number.POSITIVE_INFINITY : timestamp
}

function getCanonicalLedger(ledgers: LedgerResponse[]): LedgerResponse | null {
  return ledgers.reduce<LedgerResponse | null>((canonical, ledger) => {
    if (canonical === null) return ledger
    return getLedgerCreatedAtMs(ledger.created_at) < getLedgerCreatedAtMs(canonical.created_at)
      ? ledger
      : canonical
  }, null)
}

function getErrorMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) return error.message
  return 'Request failed, please try again'
}

export function CategoriesPage() {
  const categoriesQuery = useCategories()
  const createCategory = useCreateCategory()
  const updateCategory = useUpdateCategory()
  const deleteCategory = useDeleteCategory()
  const bulkDeleteCategories = useBulkDeleteCategories()
  const reorderCategories = useReorderCategories()

  const { data: ledgersRes } = useListLedgersLedgersGet()
  const ledgers: LedgerResponse[] =
    ledgersRes && 'items' in ledgersRes && Array.isArray(ledgersRes.items) ? ledgersRes.items : []
  const canonicalLedger = getCanonicalLedger(ledgers)

  const items = categoriesQuery.data?.items ?? []
  const [query, setQuery] = useState('')
  const [typeFilter, setTypeFilter] = useState<'all' | CategoryType>('all')
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [deleteTarget, setDeleteTarget] = useState<CategoryRecord | null>(null)
  const [bulkDeleting, setBulkDeleting] = useState(false)
  const [draft, setDraft] = useState<null | {
    mode: 'group' | 'label'
    defaultType: CategoryType
    defaultParentId?: string | null
  }>(null)
  const [focusNameId, setFocusNameId] = useState<string | null>(null)
  const [focusNameNonce, setFocusNameNonce] = useState(0)
  const [activeGroupId, setActiveGroupId] = useState<string | null>(null)

  const tree = useMemo(() => buildCategoryTree(items), [items])
  const visibleTree = useMemo(
    () => filterCategoryTree(tree, { query, type: typeFilter }),
    [query, tree, typeFilter]
  )
  const roots = useMemo(() => items.filter((item) => !item.parent_id), [items])
  const availableGroups = useMemo(
    () => tree.filter((node) => node.isGroup || !node.parent_id),
    [tree]
  )

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== 'e') return
      const target = event.target as HTMLElement | null
      if (target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return
      const firstSelected = [...selectedIds][0]
      if (!firstSelected) return
      event.preventDefault()
      setFocusNameId(firstSelected)
      setFocusNameNonce((value) => value + 1)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedIds])

  const toggleSelect = useCallback(
    (id: string) => {
      setSelectedIds((prev) => toggleCategoryTreeSelection(prev, tree, id))
    },
    [tree]
  )

  const toggleSelectAll = useCallback((ids: string[]) => {
    setSelectedIds((prev) => {
      const allSelected = ids.length > 0 && ids.every((id) => prev.has(id))
      if (allSelected) return new Set()
      return new Set(ids)
    })
  }, [])

  const onPatch = useCallback(
    async (
      id: string,
      patch: {
        name?: string
        notes?: string | null
        color?: string | null
        parent_id?: string | null
      }
    ) => {
      try {
        await updateCategory.mutateAsync({ id, input: patch })
      } catch (error) {
        toast.error('Could not update category', { description: getErrorMessage(error) })
      }
    },
    [updateCategory]
  )

  const confirmDelete = async () => {
    if (!deleteTarget) return
    try {
      await deleteCategory.mutateAsync(deleteTarget.id)
      setSelectedIds((prev) => {
        const next = new Set(prev)
        next.delete(deleteTarget.id)
        return next
      })
      toast.success('Category deleted')
      setDeleteTarget(null)
    } catch (error) {
      toast.error('Could not delete category', { description: getErrorMessage(error) })
    }
  }

  const onBulkDelete = async () => {
    const ids = [...selectedIds]
    if (ids.length === 0) return
    if (!confirm(`Delete ${ids.length} categor${ids.length === 1 ? 'y' : 'ies'}?`)) return
    setBulkDeleting(true)
    try {
      const deletedCount = await bulkDeleteCategories.mutateAsync(ids)
      setSelectedIds(new Set())
      toast.success(`${deletedCount} categor${deletedCount === 1 ? 'y' : 'ies'} deleted`)
    } catch (error) {
      toast.error('Could not delete selection', { description: getErrorMessage(error) })
    } finally {
      setBulkDeleting(false)
    }
  }

  const onBulkChangeGroup = async (parentId: string | null) => {
    const ids = [...selectedIds]
    setBulkDeleting(true)
    try {
      const changes = ids.map((id) => {
        const item = items.find((row) => row.id === id)
        if (!item) throw new Error('A selected category no longer exists')
        if (parentId === id) throw new Error('A category cannot be moved into itself')
        if (parentId) {
          const parent = items.find((row) => row.id === parentId)
          if (!parent || parent.parent_id || parent.type !== item.type) {
            throw new Error('Every selected category must match the destination group type')
          }
          if (item.parent_id == null && tree.some((node) => node.id === id && node.isGroup)) {
            throw new Error('Move child labels before moving a category group')
          }
        }
        return {
          id,
          parent_id: parentId,
          sort_order: item.sort_order ?? 0,
        }
      })
      await reorderCategories.mutateAsync(changes)
      toast.success(`${changes.length} categor${changes.length === 1 ? 'y' : 'ies'} moved`)
    } catch (error) {
      toast.error('Could not change group', { description: getErrorMessage(error) })
    } finally {
      setBulkDeleting(false)
    }
  }

  const onReorder = async (activeId: string, overId: string) => {
    const active = items.find((item) => item.id === activeId)
    const over = items.find((item) => item.id === overId)
    if (!active || !over) return

    // Same parent sibling reorder, or drop onto a root to reparent (labels only).
    let nextParentId = active.parent_id ?? null
    if (!over.parent_id && active.parent_id !== over.id && active.id !== over.id) {
      // Dropping onto a root: reparent label under that root (not cross-type, not nesting a group).
      const activeIsGroup = items.some((item) => item.parent_id === active.id)
      if (!activeIsGroup && over.type === active.type) {
        nextParentId = over.id
      }
    } else {
      nextParentId = over.parent_id ?? null
    }

    if (nextParentId) {
      const parent = items.find((item) => item.id === nextParentId)
      if (!parent || parent.parent_id || parent.type !== active.type) return
      if (items.some((item) => item.parent_id === active.id)) return
    }

    const siblings = items
      .filter((item) => (item.parent_id ?? null) === nextParentId && item.type === active.type)
      .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.name.localeCompare(b.name))

    const withoutActive = siblings.filter((item) => item.id !== activeId)
    const overIndex = withoutActive.findIndex((item) => item.id === overId)
    const insertAt = overIndex >= 0 ? overIndex : withoutActive.length
    const nextOrder = [...withoutActive]
    nextOrder.splice(insertAt, 0, { ...active, parent_id: nextParentId })

    try {
      await reorderCategories.mutateAsync(
        nextOrder.map((item, index) => ({
          id: item.id,
          parent_id: nextParentId,
          sort_order: index,
        }))
      )
    } catch (error) {
      toast.error('Could not reorder', { description: getErrorMessage(error) })
    }
  }

  const defaultDraftType: CategoryType = typeFilter === 'all' ? 'expense' : typeFilter

  return (
    <div className="relative flex min-h-0 flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Categories' }]} />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main className="px-10 pb-20 pt-10 lg:px-20 lg:pt-12">
          <div className="w-full">
            <header className="mb-8">
              <h1 className="text-2xl font-medium tracking-[-0.03em] text-zinc-950">Categories</h1>
              <p className="mt-2 max-w-xl text-sm leading-6 text-zinc-500">
                Organize transactions with reusable groups and nested labels.
              </p>
            </header>

            {!canonicalLedger ? (
              <div className="mb-6 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
                System not initialized. Please initialize the system in the Accounts page first.
              </div>
            ) : null}

            <div className="mb-4">
              <CategoriesToolbar
                query={query}
                typeFilter={typeFilter}
                onQueryChange={setQuery}
                onTypeFilterChange={setTypeFilter}
                disabled={!canonicalLedger}
                disableNewLabel={availableGroups.length === 0}
                onNewGroup={() => setDraft({ mode: 'group', defaultType: defaultDraftType })}
                onNewLabel={() =>
                  setDraft({
                    mode: 'label',
                    defaultType: defaultDraftType,
                    defaultParentId: activeGroupId,
                  })
                }
              />
            </div>

            {categoriesQuery.isLoading ? (
              <div className="py-16 text-center text-sm text-zinc-500">Loading categories…</div>
            ) : (
              <div className="-ml-[72px] -mr-16 w-[calc(100%+8.5rem)] min-w-0 overflow-x-auto pl-[72px] pr-16">
                <CategoryTreeTable
                  nodes={visibleTree}
                  selectedIds={selectedIds}
                  onToggleSelect={toggleSelect}
                  onToggleSelectAll={toggleSelectAll}
                  onPatch={onPatch}
                  onDelete={setDeleteTarget}
                  onReorder={(activeId, overId) => void onReorder(activeId, overId)}
                  draft={draft}
                  roots={roots}
                  focusNameId={focusNameId}
                  focusNameNonce={focusNameNonce}
                  onCancelDraft={() => setDraft(null)}
                  onCreateDraft={async (input) => {
                    try {
                      const created = await createCategory.mutateAsync({
                        name: input.name,
                        category_type: input.category_type,
                        parent_id: input.parent_id,
                        notes: input.notes || null,
                        color: input.color,
                      })
                      setDraft(null)
                      if (created.parent_id) setActiveGroupId(created.parent_id)
                      setFocusNameId(created.id)
                      toast.success(input.parent_id ? 'Label created' : 'Group created')
                    } catch (error) {
                      toast.error('Could not create category', {
                        description: getErrorMessage(error),
                      })
                    }
                  }}
                />
              </div>
            )}
          </div>
        </main>
      </div>

      <CategoryBulkBar
        selectedCount={selectedIds.size}
        roots={roots}
        busy={bulkDeleting}
        onClear={() => setSelectedIds(new Set())}
        onDelete={() => void onBulkDelete()}
        onChangeGroup={(parentId) => void onBulkChangeGroup(parentId)}
      />

      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => !open && setDeleteTarget(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {deleteTarget?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              {(deleteTarget?.transaction_count ?? 0) > 0
                ? `This category is used by ${deleteTarget?.transaction_count} transaction${
                    deleteTarget?.transaction_count === 1 ? '' : 's'
                  } and cannot be deleted because its financial history must be preserved.`
                : 'This category can be deleted only when it has no budget, installment, subscription, journal, or transaction history.'}{' '}
              Groups with child labels cannot be deleted until every child is included or moved.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel asChild>
              <Button type="button" variant="outline">
                Cancel
              </Button>
            </AlertDialogCancel>
            <AlertDialogAction asChild>
              <Button
                type="button"
                className="bg-zinc-900 text-white hover:bg-zinc-800"
                disabled={(deleteTarget?.transaction_count ?? 0) > 0}
                onClick={() => void confirmDelete()}
              >
                Delete
              </Button>
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
