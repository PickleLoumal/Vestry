import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import {
  useCreateCategoryCategoriesPost,
  useDeleteCategoryCategoriesCategoryIdDelete,
  useListCategoriesCategoriesGet,
  useListLedgersLedgersGet,
  useUpdateCategoryCategoriesCategoryIdPatch,
} from '@/shared/api'
import type { CategoryResponse, LedgerResponse } from '@/shared/api'
import { useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowDownToLine, ArrowUpFromLine, FolderOpen, Plus, X } from 'lucide-react'
import { useId, useState } from 'react'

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
  if (error instanceof Error && error.message.trim()) {
    return error.message
  }
  return 'Request failed, please try again'
}

function Modal({
  title,
  onClose,
  children,
}: {
  title: string
  onClose: () => void
  children: React.ReactNode
}) {
  return (
    <>
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        onClick={onClose}
        className="fixed inset-0 bg-zinc-900/20 backdrop-blur-sm z-40"
      />
      <motion.div
        initial={{ opacity: 0, scale: 0.95, y: 20 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.95, y: 20 }}
        transition={{ type: 'spring', damping: 25, stiffness: 300 }}
        className="fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-lg bg-white shadow-2xl z-50 p-8 rounded-2xl border border-zinc-100 max-h-[90vh] overflow-y-auto"
      >
        <div className="flex justify-between items-center mb-8">
          <h2 className="text-2xl font-light tracking-tight text-zinc-900">{title}</h2>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={onClose}
            className="-mr-2 text-zinc-400 hover:text-zinc-900"
            aria-label="Close"
          >
            <X className="h-5 w-5" />
          </Button>
        </div>
        {children}
      </motion.div>
    </>
  )
}

export function CategoriesPage() {
  const queryClient = useQueryClient()
  const [categoryModal, setCategoryModal] = useState<'create' | CategoryResponse | null>(null)

  const { data: ledgersRes } = useListLedgersLedgersGet()
  const ledgers: LedgerResponse[] =
    ledgersRes && 'items' in ledgersRes && Array.isArray(ledgersRes.items) ? ledgersRes.items : []
  const canonicalLedger = getCanonicalLedger(ledgers)

  const { data: categoriesRes } = useListCategoriesCategoriesGet()
  const categories: CategoryResponse[] =
    categoriesRes && 'items' in categoriesRes && Array.isArray(categoriesRes.items)
      ? categoriesRes.items
      : []

  const createCategory = useCreateCategoryCategoriesPost()
  const updateCategory = useUpdateCategoryCategoriesCategoryIdPatch()
  const deleteCategory = useDeleteCategoryCategoriesCategoryIdDelete()

  const incomeCategories = categories.filter((c) => c.type === 'income')
  const expenseCategories = categories.filter((c) => c.type === 'expense')

  const renderCategoryList = (items: CategoryResponse[], type: 'income' | 'expense') => {
    if (items.length === 0) {
      return (
        <div className="rounded-xl border border-zinc-100 border-dashed bg-zinc-50/50 p-8 flex flex-col items-center justify-center text-center">
          <FolderOpen className="w-6 h-6 text-zinc-300 mb-2" />
          <p className="text-sm text-zinc-400">No {type} categories yet</p>
        </div>
      )
    }

    return (
      <div className="space-y-2">
        {items.map((c) => (
          <div
            key={c.id}
            className="group flex items-center justify-between py-3 px-4 rounded-xl border border-zinc-200/60 bg-white hover:border-zinc-300 hover:shadow-sm transition-all cursor-default"
          >
            <div className="flex items-center gap-3">
              {c.parent_id ? (
                <div className="w-4 h-4 border-b-2 border-l-2 border-zinc-200 rounded-bl-sm ml-2 mr-1" />
              ) : (
                <div
                  className={cn(
                    'w-2 h-2 rounded-full',
                    type === 'income' ? 'bg-blue-500' : 'bg-orange-500'
                  )}
                />
              )}
              <span
                className={cn('text-sm text-zinc-900', c.parent_id ? 'font-normal' : 'font-medium')}
              >
                {c.name}
              </span>
            </div>

            <div className="flex gap-1 opacity-0 transition-opacity group-hover:opacity-100">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setCategoryModal(c)}
                className="h-7 text-xs font-medium text-zinc-400 hover:bg-zinc-100 hover:text-zinc-900"
              >
                Edit
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={async () => {
                  if (confirm(`Are you sure you want to delete category "${c.name}"?`)) {
                    try {
                      await deleteCategory.mutateAsync({ categoryId: c.id })
                      queryClient.invalidateQueries({ queryKey: ['/categories'] })
                    } catch (error) {
                      alert(getErrorMessage(error))
                    }
                  }
                }}
                className="h-7 text-xs font-medium text-zinc-400 hover:bg-red-50 hover:text-red-600"
              >
                Delete
              </Button>
            </div>
          </div>
        ))}
      </div>
    )
  }

  return (
    <div className="bg-white font-sans text-foreground">
      <div className="sticky top-0 z-10 flex select-none items-center justify-end border-b border-border bg-white/95 px-6 py-3 backdrop-blur supports-[backdrop-filter]:bg-white/60">
        <Button
          type="button"
          size="sm"
          onClick={() => setCategoryModal('create')}
          disabled={!canonicalLedger}
          className="bg-zinc-900 text-white shadow-sm hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Plus data-icon="inline-start" className="h-4 w-4" />
          New Category
        </Button>
      </div>

      <main className="p-6 lg:p-8">
        {!canonicalLedger && (
          <div className="mb-8 p-4 bg-amber-50 text-amber-800 text-sm rounded-lg border border-amber-200">
            System not initialized. Please initialize the system in the Accounts page first.
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-12">
          {/* Income Categories */}
          <section>
            <div className="flex items-center gap-2 mb-6">
              <div className="p-1.5 rounded-md bg-blue-50">
                <ArrowDownToLine className="w-4 h-4 text-blue-600" />
              </div>
              <h2 className="text-lg font-medium text-zinc-900">Income</h2>
            </div>
            {renderCategoryList(incomeCategories, 'income')}
          </section>

          {/* Expense Categories */}
          <section>
            <div className="flex items-center gap-2 mb-6">
              <div className="p-1.5 rounded-md bg-orange-50">
                <ArrowUpFromLine className="w-4 h-4 text-orange-600" />
              </div>
              <h2 className="text-lg font-medium text-zinc-900">Expenses</h2>
            </div>
            {renderCategoryList(expenseCategories, 'expense')}
          </section>
        </div>
      </main>

      {/* Category Modal */}
      <AnimatePresence>
        {categoryModal && canonicalLedger && (
          <Modal
            title={categoryModal === 'create' ? 'New Category' : 'Edit Category'}
            onClose={() => setCategoryModal(null)}
          >
            <CategoryForm
              category={categoryModal === 'create' ? null : categoryModal}
              categories={categories}
              onSubmit={async (data) => {
                try {
                  if (categoryModal === 'create') {
                    await createCategory.mutateAsync({
                      data: {
                        name: data.name,
                        category_type: data.categoryType,
                        parent_id: data.parentId || null,
                        notes: data.notes ?? undefined,
                      },
                    })
                  } else {
                    await updateCategory.mutateAsync({
                      categoryId: categoryModal.id,
                      data: {
                        name: data.name,
                        category_type: data.categoryType,
                        parent_id: data.parentId ?? null,
                        notes: data.notes ?? undefined,
                      },
                    })
                  }
                  queryClient.invalidateQueries({ queryKey: ['/categories'] })
                  setCategoryModal(null)
                } catch (error) {
                  alert(getErrorMessage(error))
                }
              }}
              onCancel={() => setCategoryModal(null)}
            />
          </Modal>
        )}
      </AnimatePresence>
    </div>
  )
}

function CategoryForm({
  category,
  categories,
  onSubmit,
  onCancel,
}: {
  category: CategoryResponse | null
  categories: CategoryResponse[]
  onSubmit: (data: {
    name: string
    categoryType: 'income' | 'expense'
    parentId?: string | null
    notes?: string
  }) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(category?.name ?? '')
  const [categoryType, setCategoryType] = useState<'income' | 'expense'>(
    (category?.type as 'income' | 'expense') ?? 'expense'
  )
  const [parentId, setParentId] = useState<string | ''>(category?.parent_id ?? '')
  const [notes, setNotes] = useState(category?.notes ?? '')
  const nameInputId = useId()
  const typeInputId = useId()
  const parentInputId = useId()
  const notesInputId = useId()

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!name.trim()) return
        onSubmit({
          name: name.trim(),
          categoryType,
          parentId: parentId || undefined,
          notes: notes || undefined,
        })
      }}
      className="space-y-5"
    >
      <div>
        <label htmlFor={nameInputId} className="block text-xs font-medium text-zinc-700 mb-1.5">
          Category Name
        </label>
        <input
          id={nameInputId}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. Groceries"
          required
          className="w-full px-3 py-2 border border-zinc-200 rounded-lg bg-white text-sm text-zinc-900 focus:border-zinc-400 focus:ring-1 focus:ring-zinc-400 focus:outline-none transition-all"
        />
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div>
          <label htmlFor={typeInputId} className="block text-xs font-medium text-zinc-700 mb-1.5">
            Type
          </label>
          <select
            id={typeInputId}
            value={categoryType}
            onChange={(e) => setCategoryType(e.target.value as 'income' | 'expense')}
            className="w-full px-3 py-2 border border-zinc-200 rounded-lg bg-white text-sm text-zinc-900 focus:border-zinc-400 focus:ring-1 focus:ring-zinc-400 focus:outline-none transition-all"
          >
            <option value="expense">Expense</option>
            <option value="income">Income</option>
          </select>
        </div>
        <div>
          <label htmlFor={parentInputId} className="block text-xs font-medium text-zinc-700 mb-1.5">
            Parent Category <span className="text-zinc-400 font-normal">(Optional)</span>
          </label>
          <select
            id={parentInputId}
            value={parentId}
            onChange={(e) => setParentId(e.target.value)}
            className="w-full px-3 py-2 border border-zinc-200 rounded-lg bg-white text-sm text-zinc-900 focus:border-zinc-400 focus:ring-1 focus:ring-zinc-400 focus:outline-none transition-all"
          >
            <option value="">None (Top Level)</option>
            {categories
              .filter((c) => c.id !== category?.id && c.type === categoryType)
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
          </select>
        </div>
      </div>

      <div>
        <label htmlFor={notesInputId} className="block text-xs font-medium text-zinc-700 mb-1.5">
          Notes <span className="text-zinc-400 font-normal">(Optional)</span>
        </label>
        <textarea
          id={notesInputId}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="Category details or rules..."
          rows={2}
          className="w-full px-3 py-2 border border-zinc-200 rounded-lg bg-white text-sm text-zinc-900 focus:border-zinc-400 focus:ring-1 focus:ring-zinc-400 focus:outline-none transition-all resize-none"
        />
      </div>

      <div className="flex gap-3 border-t border-zinc-100 pt-4">
        <Button type="button" variant="outline" onClick={onCancel} className="flex-1">
          Cancel
        </Button>
        <Button type="submit" className="flex-1 bg-zinc-900 text-white shadow-sm hover:bg-zinc-800">
          Save Category
        </Button>
      </div>
    </form>
  )
}
