/**
 * Light, shadcn-based editor for an existing transaction.
 * Independent from QuickAddForm (Transactions page keeps the editorial dark layout).
 */

import { useListCategoriesCategoriesGet } from '@/shared/api'
import { ArrowLeftRight } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { Field, FieldContent, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Spinner } from '@/components/ui/spinner'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn } from '@/lib/utils'
import type { TransactionType } from './TransactionTypeSelector'
import { useAccountsForType, useDeleteTransaction, useUpdateTransaction } from './api'
import { buildCategoryTree, getCategoryIcon, resolveActiveParentCategoryId } from './categoryUi'
import type { TransactionResponse } from './types'

const TAG_OPTIONS = ['日常开支', '固定支出', '意外支出'] as const
type LedgerTag = (typeof TAG_OPTIONS)[number]
const DEFAULT_TAG: LedgerTag = '日常开支'

function isLedgerTag(tag: string): tag is LedgerTag {
  return TAG_OPTIONS.includes(tag as LedgerTag)
}

function resolveFormTag(transaction: TransactionResponse): LedgerTag {
  const existingTag = transaction.tags?.find((tag): tag is LedgerTag => isLedgerTag(tag))
  if (existingTag) return existingTag
  return DEFAULT_TAG
}

function mergeFormTag(existingTags: string[] | undefined, formTag: string): string[] {
  const preservedTags = (existingTags ?? []).filter((tag) => !isLedgerTag(tag))
  return [...preservedTags, formTag]
}

export interface AccountTransactionEditFormProps {
  transaction: TransactionResponse
  defaultAccountId?: string
  onCancel: () => void
  onSaved: () => void
}

export function AccountTransactionEditForm({
  transaction,
  defaultAccountId,
  onCancel,
  onSaved,
}: AccountTransactionEditFormProps) {
  const [type, setType] = useState<TransactionType>(() => transaction.type as TransactionType)
  const [amount, setAmount] = useState(() => String(transaction.amount))
  const [description, setDescription] = useState(() => transaction.description)
  const [date, setDate] = useState(() => transaction.date)
  const [sourceAccountId, setSourceAccountId] = useState('')
  const [destinationAccountId, setDestinationAccountId] = useState('')
  const [categoryId, setCategoryId] = useState(() => transaction.category_id || '')
  const [formTag, setFormTag] = useState<LedgerTag>(() => resolveFormTag(transaction))

  const { data: accountsData, isLoading: accountsLoading } = useAccountsForType(type)
  const updateTransaction = useUpdateTransaction()
  const deleteTransaction = useDeleteTransaction()
  const { data: categoriesRes } = useListCategoriesCategoriesGet()

  const categories =
    categoriesRes && 'items' in categoriesRes && Array.isArray(categoriesRes.items)
      ? categoriesRes.items
      : []

  /** `narrowSymbol` maps HKD to bare "$" in V8 — use `symbol` so HKD stays "HK$". */
  const currencyLabel = useMemo(() => {
    const code = (transaction.currency || 'USD').toUpperCase()
    try {
      const parts = new Intl.NumberFormat('en-US', {
        style: 'currency',
        currency: code,
        currencyDisplay: 'symbol',
      }).formatToParts(0)
      return parts.find((p) => p.type === 'currency')?.value ?? code
    } catch {
      return code
    }
  }, [transaction.currency])

  const { parentCategories, subcategoryMap, categoryById } = useMemo(() => buildCategoryTree(categories, type), [categories, type])

  const activeParentId = useMemo(
    () => resolveActiveParentCategoryId(categoryId, categoryById),
    [categoryId, categoryById]
  )

  useEffect(() => {
    if (type === 'transfer') return
    if (categoryId && !categoryById.has(categoryId)) {
      setCategoryId('')
    }
  }, [type, categoryId, categoryById])

  useEffect(() => {
    if (!accountsData) return
    if (type === transaction.type) {
      const sourceMatch = accountsData.source_accounts?.find(
        (acc) => acc.name === transaction.source_account
      )
      if (sourceMatch) setSourceAccountId(sourceMatch.id)
      if (transaction.type === 'transfer') {
        const destMatch = accountsData.destination_accounts?.find(
          (acc) => acc.name === transaction.destination_account
        )
        if (destMatch) setDestinationAccountId(destMatch.id)
      }
    } else {
      if (defaultAccountId) {
        const isValidSource = accountsData.source_accounts?.some(a => a.id === defaultAccountId)
        if (isValidSource) {
          setSourceAccountId(defaultAccountId)
        } else {
          setSourceAccountId('')
        }
      } else {
        setSourceAccountId('')
      }
      setDestinationAccountId('')
    }
  }, [transaction, accountsData, type, defaultAccountId])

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

  const showType = type !== 'transfer'
  const sourceLabel = type === 'income' ? 'Source' : 'Account'
  const destinationAccounts = accountsData?.destination_accounts || []
  const transferAccountsValid =
    type !== 'transfer' || (!!destinationAccountId && destinationAccountId !== sourceAccountId)
  const updateTags = mergeFormTag(transaction.tags, formTag)

  const submitDisabled =
    !amount ||
    !description ||
    !sourceAccountId ||
    !transferAccountsValid ||
    updateTransaction.isPending

  async function handleDelete() {
    if (!confirm('Delete this transaction?')) return
    try {
      await deleteTransaction.mutateAsync(transaction.id)
      toast.success('Transaction deleted')
      onSaved()
    } catch (err) {
      console.error('Failed to delete transaction:', err)
      toast.error(err instanceof Error ? err.message : 'Could not delete transaction. Try again.')
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (submitDisabled) return
    const amt = Number.parseFloat(amount)
    if (!Number.isFinite(amt)) return
    try {
      const result = await updateTransaction.mutateAsync({
        id: transaction.id,
        type,
        amount: amt,
        description,
        date,
        source_account_id: sourceAccountId,
        ...(type === 'transfer' ? { destination_account_id: destinationAccountId } : {}),
        category_id: categoryId || null,
        tags: updateTags,
      })
      if (result.success) {
        toast.success('Transaction updated')
        onSaved()
      }
    } catch (err) {
      console.error('Failed to update transaction:', err)
      toast.error(err instanceof Error ? err.message : 'Could not save changes. Try again.')
    }
  }

  const sourceAccounts = accountsData?.source_accounts || []

  return (
    <form onSubmit={(ev) => void handleSubmit(ev)} className="flex flex-col h-full">
      <div className="grid grid-cols-1 md:grid-cols-[1fr_380px] gap-10">
        <div className="flex flex-col gap-8 pt-2">
          <Tabs
            value={type}
            onValueChange={(v) => setType(v as TransactionType)}
            className="w-full"
          >
            <TabsList className="grid w-full max-w-[400px] grid-cols-3">
              <TabsTrigger value="expense" disabled={updateTransaction.isPending}>
                Expense
              </TabsTrigger>
              <TabsTrigger value="income" disabled={updateTransaction.isPending}>
                Income
              </TabsTrigger>
              <TabsTrigger value="transfer" disabled={updateTransaction.isPending}>
                Transfer
              </TabsTrigger>
            </TabsList>
          </Tabs>

          {/* Amount Input - The Hero */}
          <div className="relative flex items-baseline gap-2 border-b border-zinc-100 focus-within:border-zinc-900 transition-colors pb-2">
            <span className="shrink-0 text-2xl font-medium tabular-nums text-muted-foreground mb-2">
              {currencyLabel}
            </span>
            <input
              type="text"
              inputMode="decimal"
              value={amount}
              onChange={(ev) => {
                const val = ev.target.value.replace(/[\uFF0E，]/g, '.')
                if (val === '' || /^\d*\.?\d*$/.test(val)) setAmount(val)
              }}
              placeholder="0.00"
              required
              disabled={updateTransaction.isPending}
              className={cn(
                'w-full text-6xl lg:text-7xl font-light tracking-tighter bg-transparent',
                'border-none focus:outline-none focus:ring-0 p-0',
                'placeholder:text-zinc-200 text-zinc-900',
                'disabled:opacity-50'
              )}
            />
          </div>

          {/* Description */}
          <div className="group relative">
            <input
              value={description}
              onChange={(ev) => setDescription(ev.target.value)}
              placeholder="What is this for?"
              required
              disabled={updateTransaction.isPending}
              className={cn(
                'w-full text-3xl font-light border-b pb-4 focus:outline-none transition-all bg-transparent',
                'border-zinc-100 focus:border-zinc-900 text-zinc-900 placeholder:text-zinc-200'
              )}
            />
            <span
              className={cn(
                'absolute bottom-0 left-0 right-0 h-px scale-x-0 group-focus-within:scale-x-100 transition-transform duration-500 origin-left',
                'bg-zinc-900'
              )}
            />
          </div>

          <FieldGroup className="gap-6 mt-4">
            <Field>
              <FieldLabel htmlFor="acct-tx-date">Date</FieldLabel>
              <FieldContent>
                <Input
                  id="acct-tx-date"
                  type="date"
                  value={date}
                  onChange={(ev) => setDate(ev.target.value)}
                  disabled={updateTransaction.isPending}
                  required
                />
              </FieldContent>
            </Field>

            {type === 'transfer' ? (
              <Field>
                <FieldLabel>Accounts</FieldLabel>
                <FieldContent>
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
                    <div className="flex flex-1 flex-col gap-1.5">
                      <span className="text-muted-foreground text-xs font-medium">From</span>
                      <Select
                        value={sourceAccountId || undefined}
                        onValueChange={setSourceAccountId}
                        disabled={updateTransaction.isPending || accountsLoading}
                      >
                        <SelectTrigger>
                          <SelectValue
                            placeholder={accountsLoading ? 'Loading…' : 'From account'}
                          />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            {sourceAccounts.map((acc) => (
                              <SelectItem key={acc.id} value={acc.id}>
                                {acc.name}
                              </SelectItem>
                            ))}
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                    </div>
                    <div
                      className="flex shrink-0 justify-center pb-2 text-muted-foreground sm:px-1"
                      aria-hidden
                    >
                      <ArrowLeftRight className="size-4" strokeWidth={1.25} />
                    </div>
                    <div className="flex flex-1 flex-col gap-1.5">
                      <span className="text-muted-foreground text-xs font-medium">To</span>
                      <Select
                        value={destinationAccountId || undefined}
                        onValueChange={setDestinationAccountId}
                        disabled={updateTransaction.isPending || accountsLoading}
                      >
                        <SelectTrigger>
                          <SelectValue placeholder={accountsLoading ? 'Loading…' : 'To account'} />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            {destinationAccounts.map((acc) => (
                              <SelectItem key={acc.id} value={acc.id}>
                                {acc.name}
                              </SelectItem>
                            ))}
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                    </div>
                  </div>
                </FieldContent>
              </Field>
            ) : (
              <Field>
                <FieldLabel>{sourceLabel}</FieldLabel>
                <FieldContent>
                  <Select
                    value={sourceAccountId || undefined}
                    onValueChange={setSourceAccountId}
                    disabled={updateTransaction.isPending || accountsLoading}
                  >
                    <SelectTrigger>
                      <SelectValue
                        placeholder={
                          accountsLoading ? 'Loading…' : `Select ${sourceLabel.toLowerCase()}`
                        }
                      />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {sourceAccounts.map((acc) => (
                          <SelectItem key={acc.id} value={acc.id}>
                            {acc.name}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </FieldContent>
              </Field>
            )}
          </FieldGroup>
        </div>

        <div className="flex flex-col gap-6 pt-2">
          <FieldGroup className="gap-6">
            {showType && (
              <Field>
                <FieldLabel>Category</FieldLabel>
                <FieldContent>
                  <div className="flex flex-col gap-4">
                    <div className="grid grid-cols-4 gap-2">
                      {parentCategories.map((cat) => {
                        const Icon = getCategoryIcon(cat.name)
                        const isActive = activeParentId === cat.id
                        return (
                          <button
                            key={cat.id}
                            type="button"
                            onClick={() => setCategoryId(cat.id)}
                            disabled={updateTransaction.isPending}
                            className={cn(
                              'flex flex-col items-center justify-center gap-1.5 rounded-xl p-3 text-xs transition-colors',
                              isActive
                                ? 'bg-zinc-900 text-white'
                                : 'bg-zinc-50 text-zinc-600 hover:bg-zinc-100',
                              updateTransaction.isPending && 'opacity-50 cursor-not-allowed'
                            )}
                          >
                            <Icon className="size-5" />
                            <span className="truncate w-full text-center">{cat.name}</span>
                          </button>
                        )
                      })}
                    </div>

                    {activeParentId && subcategoryMap.has(activeParentId) && (
                      <div className="flex flex-wrap gap-2 rounded-xl bg-zinc-50 p-3">
                        {subcategoryMap.get(activeParentId)!.map((sub) => {
                          const isSubActive = categoryId === sub.id
                          return (
                            <button
                              key={sub.id}
                              type="button"
                              onClick={() => setCategoryId(sub.id)}
                              disabled={updateTransaction.isPending}
                              className={cn(
                                'px-3 py-1.5 rounded-lg text-xs font-medium transition-colors',
                                isSubActive
                                  ? 'bg-zinc-200 text-zinc-900'
                                  : 'bg-white text-zinc-600 hover:bg-zinc-100 border border-zinc-200',
                                updateTransaction.isPending && 'opacity-50 cursor-not-allowed'
                              )}
                            >
                              {sub.name}
                            </button>
                          )
                        })}
                      </div>
                    )}
                  </div>
                </FieldContent>
              </Field>
            )}

            <Field>
              <FieldLabel htmlFor="acct-tx-tag">Ledger tag</FieldLabel>
              <FieldContent>
                <Select
                  value={formTag}
                  onValueChange={(v) => setFormTag(v as LedgerTag)}
                  disabled={updateTransaction.isPending}
                >
                  <SelectTrigger id="acct-tx-tag">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {TAG_OPTIONS.map((tag) => (
                        <SelectItem key={tag} value={tag}>
                          {tag}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </FieldContent>
            </Field>
          </FieldGroup>
        </div>
      </div>

      {updateTransaction.isError ? (
        <FieldError className="mt-4">
          {updateTransaction.error instanceof Error
            ? updateTransaction.error.message
            : 'Update failed'}
        </FieldError>
      ) : null}

      <div className="mt-8 flex flex-row flex-wrap justify-between gap-3 border-t border-border pt-6">
        <Button
          type="button"
          variant="ghost"
          className="text-red-600 hover:bg-red-50 hover:text-red-700"
          disabled={updateTransaction.isPending || deleteTransaction.isPending}
          onClick={() => void handleDelete()}
        >
          Delete
        </Button>
        <div className="flex gap-3">
          <Button
            type="button"
            variant="outline"
            disabled={updateTransaction.isPending || deleteTransaction.isPending}
            onClick={onCancel}
          >
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={submitDisabled || deleteTransaction.isPending}
            aria-busy={updateTransaction.isPending}
          >
            {updateTransaction.isPending ? (
              <>
                <Spinner data-icon="inline-start" />
                Saving…
              </>
            ) : (
              'Save changes'
            )}
          </Button>
        </div>
      </div>
    </form>
  )
}
