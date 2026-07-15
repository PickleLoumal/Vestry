/**
 * Light, shadcn-based editor for an existing transaction.
 */

import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import { ArrowLeftRightIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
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
import { Field, FieldContent, FieldError, FieldLabel } from '@/components/ui/field'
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

function EditAccountPill({ account }: { account: AccountOption }) {
  return (
    <AccountCardPill
      value={account.name}
      accountName={account.name}
      cardLast4={account.card_last4}
      network={account.card_network}
      variant="account"
      size="xs"
      className="max-w-[15rem] bg-zinc-50/80"
      textClassName="max-w-[10rem]"
    />
  )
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
  const userCurrencyCodes = useMemo(
    () =>
      Array.from(
        new Set([
          currency,
          ...(accountsData?.source_accounts ?? []).map((account) => account.currency_code),
          ...(accountsData?.destination_accounts ?? []).map((account) => account.currency_code),
        ])
      ),
    [currency, accountsData]
  )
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
    <form
      onSubmit={(ev) => void handleSubmit(ev)}
      className="flex min-h-0 h-full flex-col"
      data-testid="transaction-edit-form"
    >
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
        <Tabs
          value={type}
          onValueChange={(value) => {
            setAccountPickDraft(null)
            setType(value as TransactionType)
          }}
        >
          <TabsList className="h-8 w-full justify-start gap-6 rounded-none bg-transparent p-0">
            {(['expense', 'income', 'transfer'] as const).map((value) => (
              <TabsTrigger
                key={value}
                value={value}
                disabled={updateTransaction.isPending}
                className={cn(
                  'relative h-8 rounded-none bg-transparent px-0 py-0 text-[12px] font-normal text-zinc-400 shadow-none',
                  'after:absolute after:inset-x-0 after:bottom-0 after:h-px after:origin-left after:scale-x-0 after:bg-zinc-900 after:transition-transform',
                  'data-[state=active]:bg-transparent data-[state=active]:text-zinc-900 data-[state=active]:shadow-none data-[state=active]:after:scale-x-100'
                )}
              >
                {value === 'expense' ? 'Expense' : value === 'income' ? 'Income' : 'Transfer'}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>

        <section className="mt-5 border-b border-zinc-100 pb-5">
          <CurrencyAmountInput
            id="acct-tx"
            currency={currency}
            currencyOptions={currencyOptions}
            userCurrencyCodes={userCurrencyCodes}
            amount={amount}
            onCurrencyChange={setCurrency}
            onAmountChange={(rawValue) => {
              const value = rawValue.replace(/[\uFF0E，]/g, '.')
              if (value === '' || /^\d*\.?\d*$/.test(value)) setAmount(value)
            }}
            required
            disabled={updateTransaction.isPending}
          />
          <input
            aria-label="Description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="What is this for?"
            required
            disabled={updateTransaction.isPending}
            className="mt-5 w-full border-0 bg-transparent p-0 text-[17px] font-normal tracking-[-0.015em] text-zinc-900 outline-none placeholder:text-zinc-300 disabled:opacity-50"
          />
        </section>

        <div className="grid grid-cols-1 gap-x-6 sm:grid-cols-2">
          <Field className="gap-1 border-b border-zinc-100 py-4">
            <FieldLabel htmlFor="acct-tx-date" className="text-[10px] font-normal text-zinc-400">
              Date
            </FieldLabel>
            <FieldContent>
              <Input
                id="acct-tx-date"
                type="date"
                value={date}
                onChange={(event) => setDate(event.target.value)}
                disabled={updateTransaction.isPending}
                required
                className="h-7 rounded-none border-0 bg-transparent px-0 py-0 text-[13px] shadow-none focus-visible:ring-0 focus-visible:ring-offset-0"
              />
            </FieldContent>
          </Field>

          {type !== 'transfer' ? (
            <Field className="gap-1 border-b border-zinc-100 py-4">
              <FieldLabel
                htmlFor="acct-tx-source-account"
                className="text-[10px] font-normal text-zinc-400"
              >
                {sourceLabel}
              </FieldLabel>
              <FieldContent>
                <Select
                  value={sourceAccountId || undefined}
                  onValueChange={pickSourceAccount}
                  disabled={updateTransaction.isPending || accountsLoading}
                >
                  <SelectTrigger
                    id="acct-tx-source-account"
                    className="h-7 rounded-none border-0 bg-transparent px-0 py-0 shadow-none focus:ring-0 focus:ring-offset-0"
                  >
                    {selectedSourceAccount ? (
                      <EditAccountPill account={selectedSourceAccount} />
                    ) : (
                      <SelectValue
                        placeholder={
                          accountsLoading ? 'Loading…' : `Select ${sourceLabel.toLowerCase()}`
                        }
                      />
                    )}
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {sourceAccounts.map((account) => (
                        <SelectItem key={account.id} value={account.id}>
                          <EditAccountPill account={account} />
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </FieldContent>
            </Field>
          ) : null}
        </div>

        {type === 'transfer' ? (
          <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-end gap-3 border-b border-zinc-100 py-4">
            <Field className="min-w-0 gap-1">
              <FieldLabel
                htmlFor="acct-tx-source-account"
                className="text-[10px] font-normal text-zinc-400"
              >
                From
              </FieldLabel>
              <FieldContent>
                <Select
                  value={sourceAccountId || undefined}
                  onValueChange={pickSourceAccount}
                  disabled={updateTransaction.isPending || accountsLoading}
                >
                  <SelectTrigger
                    id="acct-tx-source-account"
                    className="h-7 rounded-none border-0 bg-transparent px-0 py-0 shadow-none focus:ring-0 focus:ring-offset-0"
                  >
                    {selectedSourceAccount ? (
                      <EditAccountPill account={selectedSourceAccount} />
                    ) : (
                      <SelectValue placeholder={accountsLoading ? 'Loading…' : 'From account'} />
                    )}
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {sourceAccounts.map((account) => (
                        <SelectItem key={account.id} value={account.id}>
                          <EditAccountPill account={account} />
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </FieldContent>
            </Field>
            <HugeiconsIcon
              icon={ArrowLeftRightIcon}
              size={14}
              strokeWidth={1.5}
              className="mb-1.5 text-zinc-300"
              aria-hidden
            />
            <Field className="min-w-0 gap-1">
              <FieldLabel
                htmlFor="acct-tx-destination-account"
                className="text-[10px] font-normal text-zinc-400"
              >
                To
              </FieldLabel>
              <FieldContent>
                <Select
                  value={destinationAccountId || undefined}
                  onValueChange={pickDestinationAccount}
                  disabled={updateTransaction.isPending || accountsLoading}
                >
                  <SelectTrigger
                    id="acct-tx-destination-account"
                    className="h-7 rounded-none border-0 bg-transparent px-0 py-0 shadow-none focus:ring-0 focus:ring-offset-0"
                  >
                    {selectedDestinationAccount ? (
                      <EditAccountPill account={selectedDestinationAccount} />
                    ) : (
                      <SelectValue placeholder={accountsLoading ? 'Loading…' : 'To account'} />
                    )}
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {destinationAccounts.map((account) => (
                        <SelectItem key={account.id} value={account.id}>
                          <EditAccountPill account={account} />
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </FieldContent>
            </Field>
          </div>
        ) : null}

        {showType && parentCategories.length > 0 ? (
          <section className="border-b border-zinc-100 py-5" aria-labelledby="edit-category-label">
            <div id="edit-category-label" className="text-[10px] font-normal text-zinc-400">
              Category
            </div>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {parentCategories.map((category) => {
                const Icon = resolveCategoryIcon({
                  iconKey: category.icon_key,
                  label: category.name,
                })
                const isActive = activeParentId === category.id
                return (
                  <button
                    key={category.id}
                    type="button"
                    aria-pressed={isActive}
                    onClick={() => setCategoryId(category.id)}
                    disabled={updateTransaction.isPending}
                    className={cn(
                      'inline-flex h-7 max-w-[9rem] items-center gap-1.5 rounded-full border px-2.5 text-[11px] transition-colors',
                      isActive
                        ? 'border-zinc-900 bg-zinc-900 text-white'
                        : 'border-zinc-200 bg-white text-zinc-500 hover:border-zinc-300 hover:text-zinc-900',
                      updateTransaction.isPending && 'cursor-not-allowed opacity-50'
                    )}
                  >
                    <Icon
                      {...CATEGORY_ICON_DISPLAY}
                      size={13}
                      strokeWidth={1.5}
                      className="shrink-0"
                    />
                    <span className="truncate">{category.name}</span>
                  </button>
                )
              })}
            </div>

            {activeParentId && subcategoryMap.has(activeParentId) ? (
              <div className="mt-3 flex flex-wrap gap-x-4 gap-y-2 border-l border-zinc-200 pl-3">
                {subcategoryMap.get(activeParentId)?.map((subcategory) => {
                  const isActive = categoryId === subcategory.id
                  return (
                    <button
                      key={subcategory.id}
                      type="button"
                      aria-pressed={isActive}
                      onClick={() => setCategoryId(subcategory.id)}
                      disabled={updateTransaction.isPending}
                      className={cn(
                        'text-[11px] transition-colors',
                        isActive
                          ? 'font-medium text-zinc-900'
                          : 'text-zinc-400 hover:text-zinc-700',
                        updateTransaction.isPending && 'cursor-not-allowed opacity-50'
                      )}
                    >
                      {subcategory.name}
                    </button>
                  )
                })}
              </div>
            ) : null}
          </section>
        ) : null}

        <div className="grid grid-cols-1 gap-x-6 sm:grid-cols-2">
          <Field className="gap-1 border-b border-zinc-100 py-4 sm:border-b-0">
            <FieldLabel htmlFor="acct-tx-tag" className="text-[10px] font-normal text-zinc-400">
              Ledger tag
            </FieldLabel>
            <FieldContent>
              <Select
                value={formTag}
                onValueChange={setFormTag}
                disabled={updateTransaction.isPending}
              >
                <SelectTrigger
                  id="acct-tx-tag"
                  className="h-7 rounded-none border-0 bg-transparent px-0 py-0 text-[13px] shadow-none focus:ring-0 focus:ring-offset-0"
                >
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

          {showType ? (
            <Field className="gap-1 py-4">
              <FieldLabel
                htmlFor="acct-tx-include-ei"
                className="text-[10px] font-normal text-zinc-400"
              >
                Monthly income/expense
              </FieldLabel>
              <FieldContent>
                <div className="flex h-7 items-center justify-between gap-3">
                  <span className="text-[13px] text-zinc-700">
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
          ) : null}
        </div>

        {updateTransaction.isError ? (
          <FieldError className="mt-3 text-[12px]">
            {updateTransaction.error instanceof Error
              ? updateTransaction.error.message
              : 'Update failed'}
          </FieldError>
        ) : null}
      </div>

      <div className="flex flex-row flex-wrap items-center justify-between gap-3 border-t border-zinc-100 bg-white px-6 py-4">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="-ml-2 text-[12px] font-normal text-red-500 hover:bg-red-50 hover:text-red-700"
          disabled={updateTransaction.isPending || deleteTransaction.isPending}
          onClick={() => void handleDelete()}
        >
          Delete
        </Button>
        <div className="flex gap-1.5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="font-normal text-zinc-500"
            disabled={updateTransaction.isPending || deleteTransaction.isPending}
            onClick={onCancel}
          >
            Cancel
          </Button>
          <Button
            type="submit"
            size="sm"
            className="px-3"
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
