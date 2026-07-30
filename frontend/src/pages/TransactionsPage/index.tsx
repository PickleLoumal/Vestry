/**
 * Transactions Page
 *
 * A minimalist, typographic-centric journal interface.
 * Overview-aligned transaction history.
 */

import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import { useCategories } from '@/features/categories/hooks'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useOutletContext, useSearchParams } from 'react-router'

import {
  TAG_FILTER_UNTAGGED,
  TransactionEditorDialog,
  TransactionList,
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from '../../components/transactions'
import { TransactionActiveFilterChips } from '../../components/transactions/TransactionFilterChips'
import type { TransactionFilterOperator } from '../../components/transactions/api'
import {
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '../../components/transactions/useTransactionBusinessTags'

type TransactionDialogState =
  | { mode: 'create' }
  | { mode: 'edit'; transaction: TransactionResponse }
  | null

function resolveActiveTagLabel(tag: string): string {
  if (tag === TAG_FILTER_UNTAGGED) return '未分类'
  return tag
}

function normalizedSearchParamValues(searchParams: URLSearchParams, key: string): string[] {
  const seen = new Set<string>()
  return searchParams.getAll(key).flatMap((raw) => {
    const value = raw.trim()
    if (!value || value.toLowerCase() === 'all' || seen.has(value)) return []
    seen.add(value)
    return [value]
  })
}

function readFilterOperator(
  searchParams: URLSearchParams,
  key: 'tag_operator' | 'category_operator'
): TransactionFilterOperator {
  return searchParams.get(key) === 'not' ? 'not' : 'any'
}

export function TransactionsPage() {
  const [transactionDialog, setTransactionDialog] = useState<TransactionDialogState>(null)
  const [searchParams, setSearchParams] = useSearchParams()
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()
  const categoriesQuery = useCategories()
  const { data: businessTagsData } = useTransactionBusinessTags()
  const activeTags = useMemo(() => normalizedSearchParamValues(searchParams, 'tag'), [searchParams])
  const categoryIds = useMemo(
    () => normalizedSearchParamValues(searchParams, 'category'),
    [searchParams]
  )
  const tagOperator = readFilterOperator(searchParams, 'tag_operator')
  const categoryOperator = readFilterOperator(searchParams, 'category_operator')

  useEffect(() => {
    if (searchParams.get('new') !== '1') return

    setTransactionDialog({ mode: 'create' })
    const next = new URLSearchParams(searchParams)
    next.delete('new')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams])
  const categoryLabels = useMemo(() => {
    const categories = categoriesQuery.data?.items ?? []
    return categoryIds.map((categoryId) => {
      const category = categories.find((item) => item.id === categoryId)
      if (category) return category.name || category.full_path
      return categoriesQuery.isLoading ? 'Loading…' : 'Unknown category'
    })
  }, [categoriesQuery.data?.items, categoriesQuery.isLoading, categoryIds])
  const tagLabels = useMemo(() => {
    const known = resolveBusinessTagOptions(businessTagsData)
    return activeTags.map((tag) => {
      const resolved = resolveActiveTagLabel(tag)
      if (tag === TAG_FILTER_UNTAGGED) return resolved
      return known.includes(tag) ? tag : resolved
    })
  }, [activeTags, businessTagsData])

  const setFilterValues = useCallback(
    (key: 'tag' | 'category', values: string[]) => {
      const next = new URLSearchParams(searchParams)
      next.delete(key)
      for (const value of values) next.append(key, value)
      if (values.length === 0) next.delete(`${key}_operator`)
      setSearchParams(next, { replace: true })
    },
    [searchParams, setSearchParams]
  )

  const setFilterOperator = (
    key: 'tag_operator' | 'category_operator',
    operator: TransactionFilterOperator
  ) => {
    const next = new URLSearchParams(searchParams)
    if (operator === 'not') next.set(key, operator)
    else next.delete(key)
    setSearchParams(next, { replace: true })
  }

  // Stable handlers so the memoized journal list skips the dialog open/close
  // re-render — mounting the create form must not re-reconcile 500 rows.
  const handleEdit = useCallback((transaction: TransactionResponse) => {
    if (isBalanceReconciliationTransaction(transaction)) return
    setTransactionDialog({ mode: 'edit', transaction })
  }, [])

  const categoriesLoading = categoriesQuery.isLoading
  const handleAddTransaction = useCallback(() => {
    if (categoryIds.length === 1 && categoriesLoading) return
    setTransactionDialog({ mode: 'create' })
  }, [categoryIds, categoriesLoading])

  const handleTagsChange = useCallback(
    (tags: string[]) => setFilterValues('tag', tags),
    [setFilterValues]
  )
  const handleCategoryIdsChange = useCallback(
    (ids: string[]) => setFilterValues('category', ids),
    [setFilterValues]
  )

  const editingTransaction =
    transactionDialog?.mode === 'edit' ? transactionDialog.transaction : null

  return (
    <div className="vestry-compact-typography flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-zinc-900 selection:bg-zinc-900 selection:text-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Transactions' }]} />

      <div className="scrollbar-hide min-h-0 flex-1 overflow-y-auto xl:overflow-hidden">
        <main
          className="mx-auto min-h-full w-full max-w-4xl p-3 select-none xl:h-full xl:min-h-0 [&_input]:select-text [&_textarea]:select-text"
          aria-label="Transactions"
        >
          <section className="relative flex min-h-[calc(100vh-7rem)] w-full max-w-4xl flex-col overflow-visible xl:h-full xl:min-h-0">
            <TransactionActiveFilterChips
              tagLabels={tagLabels}
              tagOperator={tagOperator}
              onTagOperatorChange={(operator) => setFilterOperator('tag_operator', operator)}
              onClearTag={() => setFilterValues('tag', [])}
              categoryLabels={categoryLabels}
              categoryOperator={categoryOperator}
              onCategoryOperatorChange={(operator) =>
                setFilterOperator('category_operator', operator)
              }
              onClearCategory={() => setFilterValues('category', [])}
            />
            <div className="scrollbar-hide -mx-2 flex min-h-0 flex-1 flex-col overflow-visible px-2 xl:overflow-y-auto xl:pr-3">
              <div className="flex min-h-0 flex-1 flex-col pb-4 pt-5">
                <TransactionList
                  onEdit={handleEdit}
                  onAddTransaction={handleAddTransaction}
                  activeTags={activeTags}
                  onTagsChange={handleTagsChange}
                  tagOperator={tagOperator}
                  categoryIds={categoryIds}
                  onCategoryIdsChange={handleCategoryIdsChange}
                  categoryOperator={categoryOperator}
                />
              </div>
            </div>
          </section>
        </main>
      </div>

      <TransactionEditorDialog
        open={transactionDialog !== null}
        transaction={editingTransaction}
        categories={categoriesQuery.data?.items ?? []}
        initialCategoryId={categoryIds.length === 1 ? categoryIds[0] : null}
        initialTag={activeTags.length === 1 ? activeTags[0] : null}
        fxRates={layoutContext?.marketData?.fx_rates}
        fxRatesLoading={layoutContext?.marketLoading ?? false}
        onOpenChange={(open) => {
          if (!open) setTransactionDialog(null)
        }}
      />
    </div>
  )
}
