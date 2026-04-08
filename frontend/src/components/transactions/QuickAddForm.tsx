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
  buildCategoryTree,
  CATEGORY_ICON_DISPLAY,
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
  const isEditing = false

  // Form state
  const [type, setType] = useState<TransactionType>('expense')
  const [amount, setAmount] = useState('')
  const [description, setDescription] = useState('')
  const [date, setDate] = useState(getTodayISO())
  const [sourceAccountId, setSourceAccountId] = useState('')
  const [destinationAccountId, setDestinationAccountId] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [activeParentCategoryId, setActiveParentCategoryId] = useState('')
  const [formTag, setFormTag] = useState<string>(() => resolveFormTag(selectedTag, [...BUSINESS_TAG_FALLBACK]))

  // API queries
  const { data: accountsData, isLoading: accountsLoading } = useAccountsForType(type)
  const createTransaction = useCreateTransaction()
  const { data: businessTagsData } = useTransactionBusinessTags()
  const tagOptions = useMemo(
    () => resolveBusinessTagOptions(businessTagsData),
    [businessTagsData]
  )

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
        'p-12 lg:p-20 min-h-full flex flex-col justify-center relative overflow-hidden transition-colors duration-500 font-sans',
        isEditing ? 'bg-zinc-900' : 'bg-white',
        className
      )}
    >
      {/* Background Noise Texture */}
      <div className="absolute inset-0 bg-noise opacity-50 pointer-events-none" />

      <form onSubmit={handleSubmit} className="max-w-xl w-full mx-auto space-y-20 relative z-10">
        {/* Header / Type Selector */}
        <div className="space-y-8 animate-slide-up" style={{ animationDelay: '0.1s' }}>
          <TransactionTypeSelector
            value={type}
            onChange={setType}
            disabled={isPending}
            darkMode={isEditing}
          />
        </div>

        {/* Amount Input - The Hero */}
        <div className="relative group animate-slide-up" style={{ animationDelay: '0.2s' }}>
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
            autoFocus
            disabled={isPending}
            className={cn(
              'w-full py-4 text-8xl lg:text-9xl font-light tracking-tighter bg-transparent',
              'border-none focus:outline-none focus:ring-0',
              isEditing
                ? 'placeholder:text-zinc-800 text-white'
                : 'placeholder:text-zinc-100 text-zinc-900',
              'transition-colors duration-300',
              'disabled:opacity-50'
            )}
          />
          <span
            className={cn(
              'absolute top-4 -left-16 text-3xl font-light mt-6 select-none transition-colors',
              isEditing
                ? 'text-zinc-700 group-hover:text-zinc-600'
                : 'text-zinc-200 group-hover:text-zinc-300'
            )}
          >
            HK$
          </span>
        </div>

        {/* Main Details Grid */}
        <div
          className="grid grid-cols-1 gap-16 animate-slide-up"
          style={{ animationDelay: '0.3s' }}
        >
          {/* Description */}
          <div className="group relative">
            <input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="What is this for?"
              required
              disabled={isPending}
              className={cn(
                'w-full text-3xl font-light border-b pb-4 focus:outline-none transition-all bg-transparent',
                isEditing
                  ? 'border-zinc-800 focus:border-white text-white placeholder:text-zinc-700'
                  : 'border-zinc-100 focus:border-zinc-900 text-zinc-900 placeholder:text-zinc-200'
              )}
            />
            <span
              className={cn(
                'absolute bottom-0 left-0 w-full h-px scale-x-0 group-focus-within:scale-x-100 transition-transform duration-500 origin-left',
                isEditing ? 'bg-white' : 'bg-zinc-900'
              )}
            />
          </div>

          {/* Date | Account & Category */}
          <div className="grid grid-cols-2 gap-x-16 gap-y-16">
            {/* Date */}
            <div className="group relative">
              <label
                className={cn(
                  'block text-[11px] font-medium mb-4 transition-colors',
                  isEditing
                    ? 'text-zinc-600 group-focus-within:text-white'
                    : 'text-zinc-500 group-focus-within:text-zinc-900'
                )}
              >
                Date
              </label>
              <input
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
                disabled={isPending}
                className={cn(
                  'w-full text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent font-mono',
                  isEditing
                    ? 'border-zinc-800 focus:border-white text-white'
                    : 'border-zinc-100 focus:border-zinc-900 text-zinc-900'
                )}
              />
            </div>

            {/* Source / From account — transfer: From ↔ To inline */}
            {type === 'transfer' ? (
              <div className="col-span-2">
                <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-end gap-x-3 sm:gap-x-5">
                  <div className="group relative min-w-0">
                    <label
                      className={cn(
                        'block text-[11px] font-medium mb-4 transition-colors',
                        isEditing
                          ? 'text-zinc-600 group-focus-within:text-white'
                          : 'text-zinc-500 group-focus-within:text-zinc-900'
                      )}
                    >
                      From
                    </label>
                    <select
                      value={sourceAccountId}
                      onChange={(e) => setSourceAccountId(e.target.value)}
                      disabled={isPending || accountsLoading}
                      className={cn(
                        'w-full min-w-0 text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer',
                        isEditing
                          ? 'border-zinc-800 focus:border-white text-white'
                          : 'border-zinc-100 focus:border-zinc-900 text-zinc-900'
                      )}
                    >
                      <option value="" disabled className="text-zinc-900">
                        {accountsLoading ? 'Loading...' : 'Select'}
                      </option>
                      {sourceAccounts.map((acc) => (
                        <option key={acc.id} value={acc.id} className="text-zinc-900">
                          {acc.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex shrink-0 justify-center pb-2.5" aria-hidden>
                    <ArrowLeftRight
                      className={cn(
                        'size-[18px] sm:size-5',
                        isEditing ? 'text-zinc-500' : 'text-zinc-400'
                      )}
                      strokeWidth={1.25}
                    />
                  </div>
                  <div className="group relative min-w-0">
                    <label
                      className={cn(
                        'block text-[11px] font-medium mb-4 transition-colors',
                        isEditing
                          ? 'text-zinc-600 group-focus-within:text-white'
                          : 'text-zinc-500 group-focus-within:text-zinc-900'
                      )}
                    >
                      To
                    </label>
                    <select
                      value={destinationAccountId}
                      onChange={(e) => setDestinationAccountId(e.target.value)}
                      disabled={isPending || accountsLoading}
                      className={cn(
                        'w-full min-w-0 text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer',
                        isEditing
                          ? 'border-zinc-800 focus:border-white text-white'
                          : 'border-zinc-100 focus:border-zinc-900 text-zinc-900'
                      )}
                    >
                      <option value="" disabled className="text-zinc-900">
                        {accountsLoading ? 'Loading...' : 'Select'}
                      </option>
                      {destinationAccounts.map((acc) => (
                        <option key={acc.id} value={acc.id} className="text-zinc-900">
                          {acc.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              </div>
            ) : (
              <div className={cn('group relative', !showType && 'col-span-2')}>
                <label
                  className={cn(
                    'block text-[11px] font-medium mb-4 transition-colors',
                    isEditing
                      ? 'text-zinc-600 group-focus-within:text-white'
                      : 'text-zinc-500 group-focus-within:text-zinc-900'
                  )}
                >
                  {sourceLabel}
                </label>
                <select
                  value={sourceAccountId}
                  onChange={(e) => setSourceAccountId(e.target.value)}
                  disabled={isPending || accountsLoading}
                  className={cn(
                    'w-full text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer',
                    isEditing
                      ? 'border-zinc-800 focus:border-white text-white'
                      : 'border-zinc-100 focus:border-zinc-900 text-zinc-900'
                  )}
                >
                  <option value="" disabled className="text-zinc-900">
                    {accountsLoading ? 'Loading...' : 'Select'}
                  </option>
                  {sourceAccounts.map((acc) => (
                    <option key={acc.id} value={acc.id} className="text-zinc-900">
                      {acc.name}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Categories (hidden for transfer) */}
            {showType && (
              <div className="col-span-2 space-y-6">
                <div className="space-y-4">
                  <label
                    className={cn(
                      'block text-[11px] font-medium transition-colors',
                      isEditing ? 'text-zinc-600' : 'text-zinc-500'
                    )}
                  >
                    Category
                  </label>
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                    {parentCategories.map((cat) => {
                      const Icon = resolveCategoryIcon({ iconKey: cat.icon_key, label: cat.name })
                      const isActive = activeParentCategoryId === cat.id
                      const childCount = subcategoryMap.get(cat.id)?.length ?? 0
                      const isLeaf = cat.is_leaf ?? childCount === 0
                      return (
                        <button
                          key={cat.id}
                          type="button"
                          onClick={() => handleParentCategorySelect(cat.id)}
                          disabled={isPending}
                          title={cat.full_path ?? cat.name}
                          aria-label={cat.full_path ?? cat.name}
                          className={cn(
                            'cursor-pointer rounded-[20px] border p-4 text-left transition-all duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/60 focus-visible:ring-offset-2',
                            isEditing
                              ? 'focus-visible:ring-offset-zinc-900'
                              : 'focus-visible:ring-offset-white',
                            isActive
                              ? isEditing
                                ? 'border-white bg-white text-zinc-900'
                                : 'border-zinc-900 bg-zinc-900 text-white'
                              : isEditing
                                ? 'border-zinc-800 text-zinc-300 hover:border-zinc-600 hover:text-white'
                                : 'border-zinc-200 text-zinc-700 hover:border-zinc-400 hover:text-zinc-900',
                            isPending && 'opacity-50'
                          )}
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div
                              className={cn(
                                'flex size-10 shrink-0 items-center justify-center rounded-[14px] transition-colors',
                                isActive
                                  ? isEditing
                                    ? 'bg-zinc-100 text-zinc-900'
                                    : 'bg-white/10 text-white'
                                  : isEditing
                                    ? 'bg-zinc-800 text-zinc-400'
                                    : 'bg-zinc-100 text-zinc-500'
                              )}
                            >
                              <Icon {...CATEGORY_ICON_DISPLAY} size={16} className="shrink-0" aria-hidden />
                            </div>
                            <span
                              className={cn(
                                'text-[10px] font-medium',
                                isActive
                                  ? isEditing
                                    ? 'text-zinc-500'
                                    : 'text-zinc-300'
                                  : 'text-zinc-400'
                              )}
                            >
                              {isLeaf ? 'single' : `${childCount} sub`}
                            </span>
                          </div>
                          <div className="mt-4 text-sm font-medium tracking-tight">{cat.name}</div>
                        </button>
                      )
                    })}
                  </div>
                </div>

                {activeParentCategoryId && subcategoryOptions.length > 0 && (
                  <div className="space-y-4">
                    <label
                      className={cn(
                        'block text-[11px] font-medium transition-colors',
                        isEditing ? 'text-zinc-600' : 'text-zinc-500'
                      )}
                    >
                      Subcategory
                    </label>
                    <div className="flex flex-wrap gap-2.5">
                      {subcategoryOptions.map((cat) => (
                        <button
                          key={cat.id}
                          type="button"
                          onClick={() => handleSubcategorySelect(cat.id)}
                          disabled={isPending}
                          className={cn(
                            'cursor-pointer rounded-full border px-4 py-2 text-[12px] font-medium tracking-tight transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/60 focus-visible:ring-offset-2',
                            isEditing
                              ? 'focus-visible:ring-offset-zinc-900'
                              : 'focus-visible:ring-offset-white',
                            categoryId === cat.id
                              ? isEditing
                                ? 'border-white bg-white text-zinc-900'
                                : 'border-zinc-900 bg-zinc-900 text-white'
                              : isEditing
                                ? 'border-zinc-800 text-zinc-300 hover:border-zinc-600 hover:text-white'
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
                  <div
                    className={cn(
                      'inline-flex items-center rounded-full border px-3 py-1.5 text-[11px] font-medium tracking-tight',
                      isEditing ? 'border-zinc-800 text-zinc-400' : 'border-zinc-200 text-zinc-500'
                    )}
                  >
                    {selectedCategoryPath}
                  </div>
                )}
                <input type="hidden" name="category_id" value={categoryId} readOnly />
              </div>
            )}

            <div className={cn('group relative', showType && 'col-span-2')}>
              <label
                className={cn(
                  'block text-[11px] font-medium mb-4 transition-colors',
                  isEditing
                    ? 'text-zinc-600 group-focus-within:text-white'
                    : 'text-zinc-500 group-focus-within:text-zinc-900'
                )}
              >
                Tag
              </label>
              <select
                value={formTag}
                onChange={(e) => setFormTag(e.target.value)}
                disabled={isPending}
                className={cn(
                  'w-full text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer',
                  isEditing
                    ? 'border-zinc-800 focus:border-white text-white'
                    : 'border-zinc-100 focus:border-zinc-900 text-zinc-900'
                )}
              >
                {tagOptions.map((tag) => (
                  <option key={tag} value={tag} className="text-zinc-900">
                    {tag}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>

        {/* Action Bar */}
        <div
          className="pt-12 flex items-center justify-end gap-4 animate-slide-up"
          style={{ animationDelay: '0.4s' }}
        >
          <Button
            type="submit"
            disabled={
              !amount || !description || !sourceAccountId || !transferAccountsValid || isPending
            }
            aria-busy={isPending}
            className={cn(
              'h-auto rounded-full px-10 py-6 text-[11px] font-medium transition-all duration-500',
              'hover:scale-105 active:scale-95 disabled:translate-y-4 disabled:scale-90 disabled:opacity-0',
              isEditing
                ? 'bg-white text-zinc-900 hover:bg-zinc-200'
                : 'bg-zinc-900 text-white hover:bg-black'
            )}
          >
            {isPending ? (
              <>
                <Spinner
                  data-icon="inline-start"
                  className={isEditing ? 'text-zinc-900' : 'text-white'}
                />
                {isEditing ? 'Update' : 'Save'}
              </>
            ) : isEditing ? (
              'Update'
            ) : (
              'Save'
            )}
          </Button>
        </div>

        {/* Error Message */}
        {createTransaction.isError && (
          <p className="text-red-500 text-xs font-mono text-center animate-fade-in">
            {createTransaction.error?.message || 'Something went wrong'}
          </p>
        )}

        {/* AI Parse Input — ChatInput style, at bottom */}
        <div
          className={cn(
            'pt-12 mt-8 border-t animate-slide-up',
            isEditing ? 'border-zinc-800' : 'border-zinc-100'
          )}
          style={{ animationDelay: '0.5s' }}
        >
          <AiParseInput selectedTag={formTag} onParsed={onParsed} darkMode={isEditing} />
        </div>
      </form>
    </div>
  )
}
