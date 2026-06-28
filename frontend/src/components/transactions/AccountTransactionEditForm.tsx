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
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn, formatCurrency } from '@/lib/utils'
import currencyCodes from '@/shared/currency-codes.json'
import type { TransactionType } from './TransactionTypeSelector'
import { useAccountsForType, useDeleteTransaction, useUpdateTransaction } from './api'
import { resolveCategoryIcon } from './categoryResolve'
import {
  CATEGORY_ICON_DISPLAY,
  buildCategoryTree,
  resolveActiveParentCategoryId,
} from './categoryUi'
import type { AccountOption, AccountsForTypeResponse, TransactionResponse } from './types'
import {
  BUSINESS_TAG_FALLBACK,
  mergeFormTagsForUpdate,
  resolveBusinessTagOptions,
  resolveFormTagFromTags,
  useTransactionBusinessTags,
} from './useTransactionBusinessTags'

const CURRENCIES = currencyCodes as string[]
const SOURCE_LINKED_ENTRY_KINDS = new Set([
  'subscription_charge',
  'installment_charge',
  'installment_adjustment',
])

function editableTransactionAmount(transaction: TransactionResponse): number {
  return transaction.original_amount ?? transaction.amount
}

function editableTransactionCurrency(transaction: TransactionResponse): string {
  return (transaction.original_currency || transaction.currency || 'HKD').toUpperCase()
}

function sourceLinkedEntryKind(transaction: TransactionResponse): string | null {
  const kind = (transaction.entry_kind ?? '').trim().toLowerCase()
  return SOURCE_LINKED_ENTRY_KINDS.has(kind) ? kind : null
}

function sourceIfInList(sources: AccountOption[], defaultAccountId: string | undefined): string {
  return defaultAccountId && sources.some((a) => a.id === defaultAccountId) ? defaultAccountId : ''
}

function matchAccountInOptions(
  options: AccountOption[],
  id: string | null | undefined,
  displayName: string
): string {
  if (id) {
    const byId = options.find((a) => a.id === id)
    if (byId) return byId.id
  }
  return options.find((a) => a.name === displayName)?.id ?? ''
}

/** Derives default account IDs from the server row + loaded options (same render as data — no effect ordering). */
function computeBaselineAccountIds(input: {
  accountsData: AccountsForTypeResponse | undefined
  formType: TransactionType
  transaction: TransactionResponse
  defaultAccountId: string | undefined
}): { source: string; dest: string } {
  const { accountsData, formType, transaction, defaultAccountId } = input
  if (!accountsData) {
    return { source: '', dest: '' }
  }

  const sources = accountsData.source_accounts ?? []
  const dests = accountsData.destination_accounts ?? []
  const txTypeNorm = (transaction.type || '').toLowerCase()

  if (formType !== txTypeNorm) {
    return { source: sourceIfInList(sources, defaultAccountId), dest: '' }
  }

  if (formType === 'transfer') {
    const source = matchAccountInOptions(
      sources,
      transaction.source_account_id,
      transaction.source_account
    )
    let dest = matchAccountInOptions(
      dests,
      transaction.destination_account_id,
      transaction.destination_account
    )
    if (source && (!dest || dest === source) && dests.length) {
      dest = dests.find((d) => d.id !== source)?.id ?? dests[0]?.id ?? ''
    }
    return { source, dest }
  }

  let source = matchAccountInOptions(
    sources,
    transaction.source_account_id,
    transaction.source_account
  )
  if (!source) {
    source = sourceIfInList(sources, defaultAccountId)
  }
  return { source, dest: '' }
}

function coalesceTransferDestination(input: {
  dests: AccountOption[]
  sourceAccountId: string
  baselineDest: string
  userDest: string | undefined
}): string {
  const { dests, sourceAccountId, baselineDest, userDest } = input
  if (!dests.length) return ''

  if (!sourceAccountId) {
    return userDest !== undefined ? userDest : baselineDest
  }

  if (userDest !== undefined && userDest !== sourceAccountId) {
    return userDest
  }

  const preferred = userDest !== undefined ? userDest : baselineDest
  if (preferred && preferred !== sourceAccountId) {
    return preferred
  }

  return dests.find((d) => d.id !== sourceAccountId)?.id ?? dests[0]?.id ?? ''
}

const TX_TOAST_DECIMALS = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

function truncateForToast(value: string, maxLen: number): string {
  const t = value.trim()
  if (t.length <= maxLen) return t
  return `${t.slice(0, Math.max(0, maxLen - 1))}…`
}

function buildTransactionUpdatedToastDescription(input: {
  type: TransactionType
  amount: number
  currency: string
  date: string
  description: string
  sourceAccountName: string
  destinationAccountName?: string | null
  categoryLabel?: string | null
  ledgerTag?: string | null
}): string {
  const {
    type,
    amount,
    currency,
    date,
    description: desc,
    sourceAccountName,
    destinationAccountName,
    categoryLabel,
    ledgerTag,
  } = input

  const signed =
    type === 'expense'
      ? `-${formatCurrency(amount, currency, TX_TOAST_DECIMALS)}`
      : type === 'income'
        ? `+${formatCurrency(amount, currency, TX_TOAST_DECIMALS)}`
        : formatCurrency(amount, currency, TX_TOAST_DECIMALS)

  const typeLabel = type === 'expense' ? 'Expense' : type === 'income' ? 'Income' : 'Transfer'
  const headline = `${date} · ${truncateForToast(desc, 56)}`
  const amountLine = `${typeLabel} · ${signed}`

  const lines = [headline, amountLine]

  if (type === 'transfer' && destinationAccountName) {
    lines.push(`${sourceAccountName} → ${destinationAccountName}`)
  } else {
    lines.push(sourceAccountName)
  }

  if (categoryLabel && type !== 'transfer') {
    lines.push(`Category · ${categoryLabel}`)
  }

  if (ledgerTag) {
    lines.push(`Tag · ${ledgerTag}`)
  }

  return lines.join('\n')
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
  const [amount, setAmount] = useState(() => String(editableTransactionAmount(transaction)))
  const [currency, setCurrency] = useState(() => editableTransactionCurrency(transaction))
  const [description, setDescription] = useState(() => transaction.description)
  const [date, setDate] = useState(() => transaction.date)
  const [accountPickDraft, setAccountPickDraft] = useState<{
    source?: string
    dest?: string
  } | null>(null)
  const [categoryId, setCategoryId] = useState(() => transaction.category_id || '')
  const [includeInEi, setIncludeInEi] = useState(() => transaction.exclude_from_ei !== true)
  const [formTag, setFormTag] = useState<string>(() =>
    resolveFormTagFromTags(transaction.tags, [...BUSINESS_TAG_FALLBACK])
  )

  const { data: accountsData, isLoading: accountsLoading } = useAccountsForType(type)
  const updateTransaction = useUpdateTransaction()
  const deleteTransaction = useDeleteTransaction()
  const { data: businessTagsData } = useTransactionBusinessTags()
  const tagOptions = useMemo(() => resolveBusinessTagOptions(businessTagsData), [businessTagsData])
  const { data: categoriesRes } = useListCategoriesCategoriesGet()

  const transactionTagsKey = useMemo(
    () => (transaction.tags ?? []).join('\x00'),
    [transaction.tags]
  )

  const categories =
    categoriesRes && 'items' in categoriesRes && Array.isArray(categoriesRes.items)
      ? categoriesRes.items
      : []

  /** `narrowSymbol` maps HKD to bare "$" in V8 — use `symbol` so HKD stays "HK$". */
  const currencyLabel = useMemo(() => {
    const code = (currency || 'USD').toUpperCase()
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
  }, [currency])

  const currencyOptions = useMemo(() => {
    if (CURRENCIES.includes(currency)) return CURRENCIES
    return [currency, ...CURRENCIES]
  }, [currency])

  const { parentCategories, subcategoryMap, categoryById } = useMemo(
    () => buildCategoryTree(categories, type),
    [categories, type]
  )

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

  // Re-resolve formTag once business-tags query has settled (avoid deps on full `transaction`)
  useEffect(() => {
    if (businessTagsData === undefined) return
    setFormTag((prev) =>
      tagOptions.includes(prev) ? prev : resolveFormTagFromTags(transaction.tags, tagOptions)
    )
  }, [businessTagsData, tagOptions, transaction.id, transactionTagsKey])

  const baselineAccountIds = useMemo(
    () =>
      computeBaselineAccountIds({
        accountsData,
        formType: type,
        transaction,
        defaultAccountId,
      }),
    [accountsData, type, transaction, defaultAccountId]
  )

  const sourceAccountId =
    accountPickDraft?.source !== undefined ? accountPickDraft.source : baselineAccountIds.source

  const destinationAccountId = useMemo(() => {
    if (type !== 'transfer') return ''
    const dests = accountsData?.destination_accounts ?? []
    return coalesceTransferDestination({
      dests,
      sourceAccountId,
      baselineDest: baselineAccountIds.dest,
      userDest: accountPickDraft?.dest,
    })
  }, [type, accountsData, sourceAccountId, baselineAccountIds.dest, accountPickDraft?.dest])

  const pickSourceAccount = (id: string) => {
    setAccountPickDraft((d) => ({ ...(d ?? {}), source: id }))
  }

  const pickDestinationAccount = (id: string) => {
    setAccountPickDraft((d) => ({ ...(d ?? {}), dest: id }))
  }

  const showType = type !== 'transfer'
  const sourceLabel = type === 'income' ? 'Source' : 'Account'
  const sourceAccounts = accountsData?.source_accounts || []
  const destinationAccounts = accountsData?.destination_accounts || []
  const selectedSourceAccount = sourceAccounts.find((account) => account.id === sourceAccountId)
  const selectedDestinationAccount = destinationAccounts.find(
    (account) => account.id === destinationAccountId
  )
  const transferAccountsValid =
    type !== 'transfer' || (!!destinationAccountId && destinationAccountId !== sourceAccountId)
  const updateTags = mergeFormTagsForUpdate(transaction.tags, formTag, tagOptions)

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
      toast.success('删除成功', {
        description: transaction.description,
      })
      onSaved()
    } catch (err) {
      console.error('Failed to delete transaction:', err)
      toast.error(err instanceof Error ? err.message : '删除失败，请重试。')
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (submitDisabled) return
    const amt = Number.parseFloat(amount)
    if (!Number.isFinite(amt)) return
    const initialAmount = editableTransactionAmount(transaction)
    const initialCurrency = editableTransactionCurrency(transaction)
    const amountChanged = Math.abs(amt - initialAmount) > 0.000001
    const currencyChanged = currency !== initialCurrency
    const originalMoneyChanged = amountChanged || currencyChanged
    const settlementCurrency = (
      type === 'transfer'
        ? selectedDestinationAccount?.currency_code
        : selectedSourceAccount?.currency_code
    )?.toUpperCase()
    const isForeignOriginalCurrency = Boolean(settlementCurrency && currency !== settlementCurrency)
    const preservedSourceEntryKind = sourceLinkedEntryKind(transaction)
    const originalMoneyPatch = originalMoneyChanged
      ? {
          entry_kind: preservedSourceEntryKind ?? (isForeignOriginalCurrency ? null : type),
          original_amount: amt,
          original_currency: currency,
          settled_amount: null,
          settled_currency: null,
          executed_fx_rate: null,
          fx_fee_amount: null,
          fx_fee_currency: null,
          fx_rate_source: null,
        }
      : {}
    try {
      const result = await updateTransaction.mutateAsync({
        id: transaction.id,
        type,
        amount: amt,
        currency,
        ...originalMoneyPatch,
        description,
        date,
        source_account_id: sourceAccountId,
        ...(type === 'transfer' ? { destination_account_id: destinationAccountId } : {}),
        category_id: categoryId || null,
        tags: updateTags,
        exclude_from_ei: !includeInEi,
      })
      if (result.success) {
        const updated = result.transaction
        const resolvedType = (updated?.type ?? type) as TransactionType
        const resolvedAmount = updated ? editableTransactionAmount(updated) : amt
        const resolvedCurrency = updated ? editableTransactionCurrency(updated) : currency
        const resolvedDate = updated?.date ?? date
        const resolvedDescription = updated?.description ?? description

        const sourceName =
          updated?.source_account ??
          sourceAccounts.find((a) => a.id === sourceAccountId)?.name ??
          'Account'

        const destinationName =
          resolvedType === 'transfer'
            ? (updated?.destination_account ??
              destinationAccounts.find((a) => a.id === destinationAccountId)?.name ??
              null)
            : null

        const resolvedCategoryId = updated?.category_id ?? categoryId
        const categoryRow = resolvedCategoryId ? categoryById.get(resolvedCategoryId) : undefined
        const categoryLabel =
          resolvedType === 'transfer'
            ? null
            : (updated?.category_path ??
              updated?.category_name ??
              categoryRow?.full_path ??
              categoryRow?.name ??
              null)

        const detail = buildTransactionUpdatedToastDescription({
          type: resolvedType,
          amount: resolvedAmount,
          currency: resolvedCurrency,
          date: resolvedDate,
          description: resolvedDescription,
          sourceAccountName: sourceName,
          destinationAccountName: destinationName,
          categoryLabel,
          ledgerTag: formTag,
        })

        const serverMessage = (result.message ?? '').trim()
        const toastDescription = serverMessage.length > 0 ? `${detail}\n\n${serverMessage}` : detail

        toast.success('编辑成功', {
          description: toastDescription,
          duration: 6000,
        })
        onSaved()
      }
    } catch (err) {
      console.error('Failed to update transaction:', err)
      toast.error(err instanceof Error ? err.message : '保存失败，请重试。')
    }
  }

  return (
    <form onSubmit={(ev) => void handleSubmit(ev)} className="flex flex-col h-full">
      <div className="grid grid-cols-1 md:grid-cols-[1fr_380px] gap-10">
        <div className="flex flex-col gap-8 pt-2">
          <Tabs
            value={type}
            onValueChange={(v) => {
              setAccountPickDraft(null)
              setType(v as TransactionType)
            }}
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
            <Select
              value={currency}
              onValueChange={(value) => setCurrency(value.toUpperCase())}
              disabled={updateTransaction.isPending}
            >
              <SelectTrigger
                id="acct-tx-currency"
                aria-label="Currency"
                className={cn(
                  'h-auto w-[6.75rem] shrink-0 border-0 bg-transparent px-0 py-0 text-muted-foreground shadow-none',
                  'focus:ring-0 focus:ring-offset-0 disabled:opacity-50'
                )}
              >
                <div className="flex min-w-0 flex-col items-start leading-none">
                  <span className="text-2xl font-medium tabular-nums">{currencyLabel}</span>
                  <span className="mt-0.5 text-[10px] font-semibold tracking-[0.14em]">
                    {currency}
                  </span>
                </div>
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {currencyOptions.map((item) => (
                    <SelectItem key={item} value={item}>
                      {item}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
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
                        onValueChange={pickSourceAccount}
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
                        onValueChange={pickDestinationAccount}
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
                    onValueChange={pickSourceAccount}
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
                        const Icon = resolveCategoryIcon({ iconKey: cat.icon_key, label: cat.name })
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
                            <Icon {...CATEGORY_ICON_DISPLAY} className="shrink-0" />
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
                  onValueChange={(v) => setFormTag(v)}
                  disabled={updateTransaction.isPending}
                >
                  <SelectTrigger id="acct-tx-tag">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {tagOptions.map((tag) => (
                        <SelectItem key={tag} value={tag}>
                          {tag}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </FieldContent>
            </Field>

            {showType && (
              <Field>
                <FieldLabel htmlFor="acct-tx-include-ei">Monthly income/expense</FieldLabel>
                <FieldContent>
                  <div className="flex items-center justify-between gap-4 rounded-lg border border-zinc-100 px-3 py-2.5">
                    <span className="text-sm font-medium text-zinc-700">
                      {includeInEi ? 'Included' : 'Excluded'}
                    </span>
                    <Switch
                      id="acct-tx-include-ei"
                      aria-label="Include in monthly income/expense"
                      checked={includeInEi}
                      onCheckedChange={setIncludeInEi}
                      disabled={updateTransaction.isPending}
                    />
                  </div>
                </FieldContent>
              </Field>
            )}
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
