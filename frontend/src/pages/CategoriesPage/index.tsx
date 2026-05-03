import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { resolveCategoryIcon } from '@/components/transactions/categoryResolve'
import {
  CATEGORY_ICON_DISPLAY,
  normalizeCategoryLedgerType,
} from '@/components/transactions/categoryUi'
import { Button } from '@/components/ui/Button'
import { LUCIDE_PICKER_ICON_NAMES, getLucideIconByName } from '@/lib/lucideIconRegistry'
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
import { useId, useMemo, useState } from 'react'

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
        {items.map((c) => {
          const RowIcon = resolveCategoryIcon({ iconKey: c.icon_key, label: c.name })
          return (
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
                <RowIcon
                  {...CATEGORY_ICON_DISPLAY}
                  size={16}
                  className="shrink-0 text-zinc-500"
                  aria-hidden
                />
                <span
                  className={cn(
                    'text-sm text-zinc-900',
                    c.parent_id ? 'font-normal' : 'font-medium'
                  )}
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
          )
        })}
      </div>
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Categories' }]}
        actions={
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
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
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
      </div>

      {/* Category Modal */}
      <AnimatePresence>
        {categoryModal && canonicalLedger && (
          <Modal
            title={categoryModal === 'create' ? 'New Category' : 'Edit Category'}
            onClose={() => setCategoryModal(null)}
          >
            <CategoryForm
              key={categoryModal === 'create' ? 'create' : categoryModal.id}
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
                        icon_key: data.iconKey?.trim() || undefined,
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
                        icon_key: data.iconKey?.trim() ? data.iconKey.trim() : null,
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

function LucideIconPickerField({
  id,
  value,
  onChange,
}: {
  id: string
  value: string
  onChange: (next: string) => void
}) {
  const [q, setQ] = useState('')
  const filtered = useMemo(() => {
    const t = q.trim().toLowerCase()
    if (!t) return LUCIDE_PICKER_ICON_NAMES
    return LUCIDE_PICKER_ICON_NAMES.filter((n) => n.toLowerCase().includes(t))
  }, [q])
  const visible = filtered.length > 360 ? filtered.slice(0, 360) : filtered
  const Preview = value ? getLucideIconByName(value) : null

  return (
    <div className="space-y-2">
      <label htmlFor={id} className="block text-xs font-medium text-zinc-700">
        Icon <span className="text-zinc-400 font-normal">(Lucide)</span>
      </label>
      <p className="text-[11px] text-zinc-500 leading-snug">
        Optional. Names match{' '}
        <a
          href="https://lucide.dev/icons/"
          target="_blank"
          rel="noreferrer"
          className="underline decoration-zinc-300 underline-offset-2 hover:text-zinc-800"
        >
          lucide.dev/icons
        </a>
        . Empty = infer from label. List uses the full{' '}
        <code className="rounded bg-zinc-100 px-1 text-[10px]">lucide-react</code> catalog (search
        below).
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-zinc-200 bg-zinc-50">
          {Preview ? (
            <Preview {...CATEGORY_ICON_DISPLAY} className="text-zinc-700" aria-hidden />
          ) : (
            <span className="text-[10px] text-zinc-400">Auto</span>
          )}
        </div>
        <input
          id={id}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="PascalCase, e.g. ShoppingBag"
          className="min-w-[12rem] flex-1 px-3 py-2 border border-zinc-200 rounded-lg bg-white text-sm text-zinc-900 focus:border-zinc-400 focus:ring-1 focus:ring-zinc-400 focus:outline-none"
          spellCheck={false}
        />
        <Button
          type="button"
          variant="outline"
          className="shrink-0 text-xs"
          onClick={() => onChange('')}
        >
          Clear
        </Button>
      </div>
      <input
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search icons…"
        className="w-full px-3 py-2 border border-zinc-200 rounded-lg bg-white text-xs text-zinc-900 focus:border-zinc-400 focus:ring-1 focus:ring-zinc-400 focus:outline-none"
      />
      <p className="text-[10px] text-zinc-400">
        {filtered.length} match{filtered.length === 1 ? '' : 'es'}
        {q.trim() === '' && filtered.length > visible.length
          ? ` — showing first ${visible.length}; search to narrow`
          : null}
      </p>
      <div className="max-h-52 overflow-y-auto rounded-lg border border-zinc-200 bg-white p-2">
        <div className="grid grid-cols-8 gap-1 sm:grid-cols-10">
          {visible.map((name) => {
            const Ic = getLucideIconByName(name)
            if (!Ic) return null
            const active = value === name
            return (
              <button
                key={name}
                type="button"
                title={name}
                onClick={() => onChange(name)}
                className={cn(
                  'flex h-9 items-center justify-center rounded-md border text-zinc-600 transition-colors',
                  active
                    ? 'border-zinc-900 bg-zinc-900 text-white'
                    : 'border-transparent hover:border-zinc-200 hover:bg-zinc-50'
                )}
              >
                <Ic
                  {...CATEGORY_ICON_DISPLAY}
                  size={18}
                  className={active ? 'text-white' : ''}
                  aria-hidden
                />
              </button>
            )
          })}
        </div>
      </div>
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
    iconKey?: string
  }) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(category?.name ?? '')
  const [categoryType, setCategoryType] = useState<'income' | 'expense'>(
    (category?.type as 'income' | 'expense') ?? 'expense'
  )
  const [parentId, setParentId] = useState<string | ''>(category?.parent_id ?? '')
  const [notes, setNotes] = useState(category?.notes ?? '')
  const [iconKey, setIconKey] = useState(category?.icon_key ?? '')
  const nameInputId = useId()
  const typeInputId = useId()
  const parentInputId = useId()
  const notesInputId = useId()
  const iconInputId = useId()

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
          iconKey,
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
              .filter(
                (c) => c.id !== category?.id && normalizeCategoryLedgerType(c) === categoryType
              )
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
          </select>
        </div>
      </div>

      <LucideIconPickerField id={iconInputId} value={iconKey} onChange={setIconKey} />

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
