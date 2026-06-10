import { useListCategoriesCategoriesGet } from '@/shared/api'
import { ArrowLeftRight } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { cn } from '../../lib/utils'
import { Button } from '../ui/Button'
import { Spinner } from '../ui/spinner'
import { AiParseInput } from './AiParseInput'
import { type TransactionType, TransactionTypeSelector } from './TransactionTypeSelector'
import { useAccountsForType, useCreateTransaction } from './api'
import { resolveCategoryIcon } from './categoryResolve'
import {
  CATEGORY_ICON_DISPLAY,
  buildCategoryTree,
  resolveActiveParentCategoryId,
} from './categoryUi'
import type { TransactionParseResponse } from './types'
import {
  BUSINESS_TAG_FALLBACK,
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from './useTransactionBusinessTags'

interface QuickAddFormProps {
  prefillFromParse?: TransactionParseResponse | null
  selectedTag?: string
  onSuccess?: () => void
  onClearPrefill?: () => void
  onParsed?: (parsed: TransactionParseResponse) => void
  className?: string
}

const DEFAULT_TAG = BUSINESS_TAG_FALLBACK[0]

const FIELD_LABEL =
  'block text-[11px] font-medium text-zinc-400 transition-colors group-focus-within:text-zinc-900'
const FIELD_CONTROL =
  'w-full border-b border-zinc-100 bg-transparent pb-2.5 text-[15px] font-light text-zinc-900 transition-colors focus:border-zinc-900 focus:outline-none'

function resolveFormTag(selectedTag: string, tagOptions: string[]): string {
  if (tagOptions.includes(selectedTag)) return selectedTag
  return tagOptions[0] ?? DEFAULT_TAG
}

function getTodayISO(): string {
  // Use local date, not UTC, to avoid timezone issues
  const now = new Date()
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function QuickAddForm({
  prefillFromParse,
  selectedTag = 'all',
  onSuccess,
  onClearPrefill,
  onParsed,
  className,
}: QuickAddFormProps) {
  // Form state
  const [type, setType] = useState<TransactionType>('expense')
  const [amount, setAmount] = useState('')
  const [description, setDescription] = useState('')
  const [date, setDate] = useState(getTodayISO())
  const [sourceAccountId, setSourceAccountId] = useState('')
  const [destinationAccountId, setDestinationAccountId] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [activeParentCategoryId, setActiveParentCategoryId] = useState('')
  const [formTag, setFormTag] = useState<string>(() =>
    resolveFormTag(selectedTag, [...BUSINESS_TAG_FALLBACK])
  )

  // API queries
  const { data: accountsData, isLoading: accountsLoading } = useAccountsForType(type)
  const createTransaction = useCreateTransaction()
  const { data: businessTagsData } = useTransactionBusinessTags()
  const tagOptions = useMemo(() => resolveBusinessTagOptions(businessTagsData), [businessTagsData])

  // Fetch ALL categories (not ledger-scoped) — categories are shared across ledgers
  const { data: categoriesRes } = useListCategoriesCategoriesGet()

  useEffect(() => {
    if (tagOptions.includes(selectedTag)) {
      setFormTag(selectedTag)
    }
  }, [selectedTag, tagOptions])

  // Populate form when AI parse result is provided (create mode with prefill)
  useEffect(() => {
    if (prefillFromParse) {
      setType(prefillFromParse.type)
      setAmount(String(prefillFromParse.amount))
      setDescription(prefillFromParse.description)
      setDate(prefillFromParse.date)
      setCategoryId(prefillFromParse.category_id || '')
      setActiveParentCategoryId('')
      if (prefillFromParse.source_account_id) {
        setSourceAccountId(prefillFromParse.source_account_id)
      }
      if (prefillFromParse.type === 'transfer' && prefillFromParse.destination_account_id) {
        setDestinationAccountId(prefillFromParse.destination_account_id)
      }
    }
  }, [prefillFromParse])

  // Resolve source account for prefill when accounts load (if not already set)
  useEffect(() => {
    if (prefillFromParse && accountsData && !prefillFromParse.source_account_id) {
      if (accountsData.source_accounts?.length && !sourceAccountId) {
        setSourceAccountId(accountsData.source_accounts[0].id)
      }
    }
  }, [prefillFromParse, accountsData, sourceAccountId])

  // Reset accounts when type changes (skip when applying AI prefill)
  useEffect(() => {
    if (prefillFromParse) return
    setSourceAccountId('')
    setDestinationAccountId('')
  }, [type, prefillFromParse])

  // Auto-select first source when data loads
  useEffect(() => {
    if (accountsData?.source_accounts?.length && !sourceAccountId) {
      setSourceAccountId(accountsData.source_accounts[0].id)
    }
  }, [accountsData, sourceAccountId])

  // Transfers require a distinct destination account
  useEffect(() => {
    if (type !== 'transfer' || !accountsData?.destination_accounts?.length || !sourceAccountId) {
      return
    }
    const dests = accountsData.destination_accounts
    const pick = dests.find((d) => d.id !== sourceAccountId) ?? dests[0]
    setDestinationAccountId((prev) => {
      if (prev && prev !== sourceAccountId) return prev
      return pick.id
    })
  }, [type, accountsData, sourceAccountId])

  useEffect(() => {
    if (
      type !== 'transfer' ||
      !sourceAccountId ||
      !destinationAccountId ||
      sourceAccountId !== destinationAccountId
    ) {
      return
    }
    const dests = accountsData?.destination_accounts ?? []
    const pick = dests.find((d) => d.id !== sourceAccountId)
    if (pick) setDestinationAccountId(pick.id)
  }, [type, sourceAccountId, destinationAccountId, accountsData])

  const resetForm = () => {
    setAmount('')
    setDescription('')
    setDate(getTodayISO())
    setCategoryId('')
    setActiveParentCategoryId('')
    setSourceAccountId('')
    setDestinationAccountId('')
    setType('expense')
    setFormTag(resolveFormTag(selectedTag, tagOptions))
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()

    if (
      !amount ||
      !description ||
      !sourceAccountId ||
      (type === 'transfer' && (!destinationAccountId || destinationAccountId === sourceAccountId))
    ) {
      return
    }

    try {
      const result = await createTransaction.mutateAsync({
        type,
        amount: Number.parseFloat(amount),
        description,
        date,
        source_account_id: sourceAccountId,
        ...(type === 'transfer' ? { destination_account_id: destinationAccountId } : {}),
        category_id: categoryId || null,
        tags: createTags,
      })

      if (result.success) {
        toast.success('记账成功', {
          description,
        })
        resetForm()
        onClearPrefill?.()
        onSuccess?.()
      }
    } catch (error) {
      console.error('Failed to save transaction:', error)
    }
  }

  const isPending = createTransaction.isPending

  const sourceAccounts = accountsData?.source_accounts || []
  const categories =
    categoriesRes && 'items' in categoriesRes && Array.isArray(categoriesRes.items)
      ? categoriesRes.items
      : []
  const { parentCategories, subcategoryMap, categoryById } = useMemo(
    () => buildCategoryTree(categories, type),
    [categories, type]
  )
  const selectedCategory = categoryId ? (categoryById.get(categoryId) ?? null) : null
  const subcategoryOptions = activeParentCategoryId
    ? (subcategoryMap.get(activeParentCategoryId) ?? [])
    : []
  const selectedCategoryPath = selectedCategory?.full_path ?? selectedCategory?.name ?? null

  useEffect(() => {
    if (!categoryId) return
    if (!categoryById.has(categoryId)) {
      setCategoryId('')
      return
    }
    const resolvedParentId = resolveActiveParentCategoryId(categoryId, categoryById)
    if (resolvedParentId && resolvedParentId !== activeParentCategoryId) {
      setActiveParentCategoryId(resolvedParentId)
    }
  }, [activeParentCategoryId, categoryById, categoryId])

  const handleParentCategorySelect = (parentId: string) => {
    setActiveParentCategoryId(parentId)
    const nextSubcategories = subcategoryMap.get(parentId) ?? []
    if (nextSubcategories.length === 0) {
      setCategoryId(parentId)
      return
    }
    if (!nextSubcategories.some((cat) => cat.id === categoryId)) {
      setCategoryId('')
    }
  }

  const handleSubcategorySelect = (nextCategoryId: string) => {
    setCategoryId(nextCategoryId)
  }

  const showType = type !== 'transfer'
  const sourceLabel = type === 'income' ? 'Source' : 'Account'
  const destinationAccounts = accountsData?.destination_accounts || []
  const transferAccountsValid =
    type !== 'transfer' || (!!destinationAccountId && destinationAccountId !== sourceAccountId)
  const createTags = formTag ? [formTag] : []

  return (
    <div
      className={cn(
        // min-h-full: match parent aside (lg:h-[calc(100vh-54px)]); avoid min-h-screen
        // forcing 100vh inside a shorter column and causing pointless vertical scroll.
        'min-h-full bg-white px-10 py-14 font-sans lg:px-14 lg:py-16 flex flex-col justify-center',
        className
      )}
    >
      <form onSubmit={handleSubmit} className="mx-auto w-full max-w-md space-y-14">
        {/* Type Selector */}
        <TransactionTypeSelector value={type} onChange={setType} disabled={isPending} />

        {/* Amount — the hero number */}
        <div className="group flex items-baseline gap-3">
          <span className="select-none text-xl font-light text-zinc-300 transition-colors group-focus-within:text-zinc-400">
            HK$
          </span>
          <input
            type="text"
            inputMode="decimal"
            value={amount}
            onChange={(e) => {
              // Allow digits and one decimal point (half-width . or full-width ．)
              const val = e.target.value.replace(/[\uFF0E，]/g, '.') // full-width period/comma → .
              if (val === '' || /^\d*\.?\d*$/.test(val)) {
                setAmount(val)
              }
            }}
            placeholder="0.00"
            required
            disabled={isPending}
            className={cn(
              'w-full min-w-0 bg-transparent py-2 text-6xl font-light tracking-tight tabular-nums lg:text-7xl',
              'border-none text-zinc-900 placeholder:text-zinc-100 focus:outline-none focus:ring-0',
              'disabled:opacity-50'
            )}
          />
        </div>

        {/* Details */}
        <div className="space-y-12">
          {/* Description */}
          <div className="group">
            <input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="What is this for?"
              required
              disabled={isPending}
              className="w-full border-b border-zinc-100 bg-transparent pb-3 text-xl font-light text-zinc-900 transition-colors placeholder:text-zinc-200 focus:border-zinc-900 focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-2 gap-x-10 gap-y-12">
            {/* Date */}
            <div className="group space-y-3">
              <label htmlFor="quick-add-date" className={FIELD_LABEL}>
                Date
              </label>
              <input
                id="quick-add-date"
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
                disabled={isPending}
                className={cn(FIELD_CONTROL, 'tabular-nums')}
              />
            </div>

            {/* Source / From account — transfer: From ↔ To inline */}
            {type === 'transfer' ? (
              <div className="col-span-2">
                <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-end gap-x-3 sm:gap-x-5">
                  <div className="group min-w-0 space-y-3">
                    <label htmlFor="quick-add-transfer-from" className={FIELD_LABEL}>
                      From
                    </label>
                    <select
                      id="quick-add-transfer-from"
                      value={sourceAccountId}
                      onChange={(e) => setSourceAccountId(e.target.value)}
                      disabled={isPending || accountsLoading}
                      className={cn(FIELD_CONTROL, 'min-w-0 cursor-pointer appearance-none')}
                    >
                      <option value="" disabled>
                        {accountsLoading ? 'Loading...' : 'Select'}
                      </option>
                      {sourceAccounts.map((acc) => (
                        <option key={acc.id} value={acc.id}>
                          {acc.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex shrink-0 justify-center pb-3" aria-hidden>
                    <ArrowLeftRight className="size-4 text-zinc-300" strokeWidth={1.25} />
                  </div>
                  <div className="group min-w-0 space-y-3">
                    <label htmlFor="quick-add-transfer-to" className={FIELD_LABEL}>
                      To
                    </label>
                    <select
                      id="quick-add-transfer-to"
                      value={destinationAccountId}
                      onChange={(e) => setDestinationAccountId(e.target.value)}
                      disabled={isPending || accountsLoading}
                      className={cn(FIELD_CONTROL, 'min-w-0 cursor-pointer appearance-none')}
                    >
                      <option value="" disabled>
                        {accountsLoading ? 'Loading...' : 'Select'}
                      </option>
                      {destinationAccounts.map((acc) => (
                        <option key={acc.id} value={acc.id}>
                          {acc.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              </div>
            ) : (
              <div className="group space-y-3">
                <label htmlFor="quick-add-source-account" className={FIELD_LABEL}>
                  {sourceLabel}
                </label>
                <select
                  id="quick-add-source-account"
                  value={sourceAccountId}
                  onChange={(e) => setSourceAccountId(e.target.value)}
                  disabled={isPending || accountsLoading}
                  className={cn(FIELD_CONTROL, 'cursor-pointer appearance-none')}
                >
                  <option value="" disabled>
                    {accountsLoading ? 'Loading...' : 'Select'}
                  </option>
                  {sourceAccounts.map((acc) => (
                    <option key={acc.id} value={acc.id}>
                      {acc.name}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Categories (hidden for transfer) */}
            {showType && (
              <div className="col-span-2 space-y-8">
                <div className="space-y-4">
                  <span className="block text-[11px] font-medium text-zinc-400">Category</span>
                  <div className="flex flex-wrap gap-2">
                    {parentCategories.map((cat) => {
                      const Icon = resolveCategoryIcon({ iconKey: cat.icon_key, label: cat.name })
                      const isActive = activeParentCategoryId === cat.id
                      return (
                        <button
                          key={cat.id}
                          type="button"
                          onClick={() => handleParentCategorySelect(cat.id)}
                          disabled={isPending}
                          title={cat.full_path ?? cat.name}
                          aria-label={cat.full_path ?? cat.name}
                          className={cn(
                            'inline-flex cursor-pointer items-center gap-2 rounded-full border px-3.5 py-2 text-[12px] font-normal tracking-tight transition-colors',
                            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/60 focus-visible:ring-offset-2 focus-visible:ring-offset-white',
                            isActive
                              ? 'border-zinc-900 bg-zinc-900 text-white'
                              : 'border-zinc-200 text-zinc-600 hover:border-zinc-400 hover:text-zinc-900',
                            isPending && 'opacity-50'
                          )}
                        >
                          <Icon
                            {...CATEGORY_ICON_DISPLAY}
                            size={13}
                            className={cn('shrink-0', isActive ? 'text-zinc-300' : 'text-zinc-400')}
                            aria-hidden
                          />
                          {cat.name}
                        </button>
                      )
                    })}
                  </div>
                </div>

                {activeParentCategoryId && subcategoryOptions.length > 0 && (
                  <div className="space-y-4">
                    <span className="block text-[11px] font-medium text-zinc-400">Subcategory</span>
                    <div className="flex flex-wrap gap-2">
                      {subcategoryOptions.map((cat) => (
                        <button
                          key={cat.id}
                          type="button"
                          onClick={() => handleSubcategorySelect(cat.id)}
                          disabled={isPending}
                          className={cn(
                            'cursor-pointer rounded-full border px-3.5 py-1.5 text-[12px] font-normal tracking-tight transition-colors',
                            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/60 focus-visible:ring-offset-2 focus-visible:ring-offset-white',
                            categoryId === cat.id
                              ? 'border-zinc-900 bg-zinc-900 text-white'
                              : 'border-zinc-200 text-zinc-600 hover:border-zinc-400 hover:text-zinc-900',
                            isPending && 'opacity-50'
                          )}
                        >
                          {cat.name}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {selectedCategoryPath && (
                  <p className="text-[11px] text-zinc-400">{selectedCategoryPath}</p>
                )}
                <input type="hidden" name="category_id" value={categoryId} readOnly />
              </div>
            )}

            <div className={cn('group space-y-3', showType && 'col-span-2')}>
              <label htmlFor="quick-add-tag" className={FIELD_LABEL}>
                Tag
              </label>
              <select
                id="quick-add-tag"
                value={formTag}
                onChange={(e) => setFormTag(e.target.value)}
                disabled={isPending}
                className={cn(FIELD_CONTROL, 'cursor-pointer appearance-none')}
              >
                {tagOptions.map((tag) => (
                  <option key={tag} value={tag}>
                    {tag}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>

        {/* Action Bar */}
        <div className="flex items-center justify-end pt-2">
          <Button
            type="submit"
            disabled={
              !amount || !description || !sourceAccountId || !transferAccountsValid || isPending
            }
            aria-busy={isPending}
            className="h-9 rounded-full bg-zinc-900 px-7 text-[12px] font-medium text-white transition-colors hover:bg-black disabled:opacity-30"
          >
            {isPending ? (
              <>
                <Spinner data-icon="inline-start" className="text-white" />
                Save
              </>
            ) : (
              'Save'
            )}
          </Button>
        </div>

        {/* Error Message */}
        {createTransaction.isError && (
          <p className="text-center text-[12px] text-rose-600">
            {createTransaction.error?.message || 'Something went wrong'}
          </p>
        )}

        {/* AI Parse Input — ChatInput style, at bottom */}
        <div className="border-t border-zinc-100 pt-10">
          <AiParseInput selectedTag={formTag} onParsed={onParsed} />
        </div>
      </form>
    </div>
  )
}
