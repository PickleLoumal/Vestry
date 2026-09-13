import {
  type AccountAssignmentLedgerAccount,
  AccountAssignmentPicker,
} from '@/components/accounts/AccountAssignmentPicker'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { MoneyParts } from '@/components/common/MoneyParts'
import {
  ArrowDown01Icon,
  ArrowDownLeft01Icon,
  ArrowLeftRightIcon,
  ArrowUpRight01Icon,
} from '@/components/common/sharpArrowIcons'
import {
  DatePickerChip,
  sourceLinkedEntryKind,
} from '@/components/transactions/AccountTransactionCreateForm'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import { useDeleteTransaction, useUpdateTransaction } from '@/components/transactions/api'
import { splitCategoryPath } from '@/components/transactions/categoryUi'
import {
  CategoryPathPreview,
  DashedAddPill,
  DetailPropertyRow,
  MetaFilledPill,
  ReviewDetailSection,
  TransactionReviewDetailEmpty,
  TransactionReviewDetailShell,
} from '@/components/transactions/review-detail'
import type { TransactionResponse, TransactionType } from '@/components/transactions/types'
import { isBalanceReconciliationTransaction } from '@/components/transactions/types'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { defaultColorForName } from '@/features/categories/categoryTree'
import type { CategoryRecord } from '@/features/categories/types'
import { cn } from '@/lib/utils'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import currencyCodes from '@/shared/currency-codes.json'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import {
  Calendar03Icon,
  Cash01Icon,
  Delete02Icon,
  HashtagIcon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

const CURRENCY_CODES = currencyCodes as string[]

const TYPE_OPTIONS: Array<{
  value: TransactionType
  label: string
  icon: IconSvgElement
}> = [
  { value: 'expense', label: 'Expense', icon: ArrowUpRight01Icon },
  { value: 'income', label: 'Income', icon: ArrowDownLeft01Icon },
  { value: 'transfer', label: 'Transfer', icon: ArrowLeftRightIcon },
]

function formatDetailDate(value: string): string {
  const [year, month, day] = value.split('-').map(Number)
  if (!year || !month || !day) return value
  return new Date(year, month - 1, day).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function categoryPathFromTransaction(transaction: TransactionResponse): string[] | null {
  const display =
    transaction.category_path ?? transaction.category_name ?? transaction.category ?? null
  if (!display?.trim()) return null
  const meta = splitCategoryPath(display)
  if (meta?.parent && meta.child) return [meta.parent, meta.child]
  if (meta?.parent) return [meta.parent]
  return display
    .split(/[>/]/)
    .map((part) => part.trim())
    .filter(Boolean)
}

function buildUpdateBase(transaction: TransactionResponse) {
  const type: TransactionType =
    transaction.type === 'expense' ||
    transaction.type === 'income' ||
    transaction.type === 'transfer'
      ? transaction.type
      : 'expense'
  return {
    type,
    amount: transaction.amount,
    currency: transaction.currency,
    description: transaction.description,
    date: transaction.date,
    source_account_id: transaction.source_account_id ?? '',
    destination_account_id: transaction.destination_account_id ?? null,
    category_id: transaction.category_id ?? null,
    tags: transaction.tags ?? null,
    original_amount: transaction.original_amount,
    original_currency: transaction.original_currency,
    settled_amount: transaction.settled_amount,
    settled_currency: transaction.settled_currency,
    executed_fx_rate: transaction.executed_fx_rate,
  }
}

function primaryAccountId(transaction: TransactionResponse): string | null {
  if (transaction.type === 'income') {
    return transaction.destination_account_id ?? transaction.source_account_id ?? null
  }
  return transaction.source_account_id ?? transaction.destination_account_id ?? null
}

function accountsForTypeChange(
  transaction: TransactionResponse,
  nextType: TransactionType
): { source_account_id: string; destination_account_id: string | null } | null {
  const primary = primaryAccountId(transaction)
  if (!primary) return null

  if (nextType === 'transfer') {
    const source = transaction.source_account_id || primary
    const destination = transaction.destination_account_id
    if (!destination || destination === source) return null
    return { source_account_id: source, destination_account_id: destination }
  }

  if (nextType === 'income') {
    return { source_account_id: primary, destination_account_id: primary }
  }

  return { source_account_id: primary, destination_account_id: null }
}

function MoneyValuePill({
  amount,
  currency,
  sign,
  disabled,
  ariaLabel,
  onSave,
}: {
  amount: number
  currency: string
  sign?: string
  disabled?: boolean
  ariaLabel: string
  onSave: (amount: number, currency: string) => Promise<void>
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(String(Math.abs(amount)))
  const [draftCurrency, setDraftCurrency] = useState(currency.toUpperCase())
  const [saving, setSaving] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    setDraft(String(Math.abs(amount)))
    setDraftCurrency(currency.toUpperCase())
    setEditing(false)
  }, [amount, currency])

  useEffect(() => {
    if (editing) inputRef.current?.focus()
  }, [editing])

  const commit = async () => {
    const nextAmount = Number(draft)
    if (!Number.isFinite(nextAmount) || nextAmount <= 0 || !draftCurrency) return
    const unchanged =
      Math.abs(nextAmount - Math.abs(amount)) < 0.000001 &&
      draftCurrency.toUpperCase() === currency.toUpperCase()
    if (unchanged) {
      setEditing(false)
      return
    }
    setSaving(true)
    try {
      await onSave(nextAmount, draftCurrency.toUpperCase())
      setEditing(false)
    } finally {
      setSaving(false)
    }
  }

  if (editing) {
    return (
      <span className="flex min-w-0 items-center gap-1.5">
        <input
          ref={inputRef}
          type="number"
          min="0"
          step="any"
          value={draft}
          disabled={disabled || saving}
          aria-label={ariaLabel}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              void commit()
            } else if (event.key === 'Escape') {
              event.preventDefault()
              setDraft(String(Math.abs(amount)))
              setDraftCurrency(currency.toUpperCase())
              setEditing(false)
            }
          }}
          className="h-6 w-24 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] tabular-nums text-zinc-700 outline-none focus-visible:ring-2 focus-visible:ring-zinc-200"
        />
        <CurrencyPicker
          id={`account-tx-money-${ariaLabel.toLowerCase().replaceAll(/\s+/g, '-')}-currency`}
          value={draftCurrency}
          currencyCodes={CURRENCY_CODES}
          userCurrencyCodes={[currency].filter(Boolean)}
          disabled={disabled || saving}
          variant="pill"
          ariaLabel={`${ariaLabel} currency`}
          onValueChange={setDraftCurrency}
        />
        <button
          type="button"
          disabled={disabled || saving || !draft.trim() || !draftCurrency}
          onClick={() => void commit()}
          className="h-6 rounded-full bg-zinc-900 px-2.5 text-[12px] font-medium text-white transition-[background-color,transform] hover:bg-zinc-700 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40"
        >
          Save
        </button>
        <button
          type="button"
          disabled={disabled || saving}
          onClick={() => {
            setDraft(String(Math.abs(amount)))
            setDraftCurrency(currency.toUpperCase())
            setEditing(false)
          }}
          className="h-6 cursor-pointer rounded-full px-2 text-[12px] text-zinc-500 transition-colors hover:text-zinc-700 disabled:pointer-events-none"
        >
          Cancel
        </button>
      </span>
    )
  }

  return (
    <button
      type="button"
      disabled={disabled}
      aria-label={ariaLabel}
      onClick={() => setEditing(true)}
      className={cn(
        'inline-flex h-6 max-w-full items-center gap-1.5 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 pr-2 text-[12px] font-medium text-zinc-700 transition-[background-color,border-color,color,transform] hover:bg-zinc-50 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40'
      )}
    >
      <MoneyParts
        amount={Math.abs(amount)}
        currency={currency}
        sign={sign}
        options={currencyMoneyOptions(currency)}
      />
      <HugeiconsIcon
        icon={ArrowDown01Icon}
        size={11}
        strokeWidth={1.7}
        className="shrink-0 text-zinc-700"
        aria-hidden
      />
    </button>
  )
}

function ClassificationPicker({
  value,
  disabled,
  onValueChange,
}: {
  value: TransactionType
  disabled?: boolean
  onValueChange: (value: TransactionType) => void
}) {
  const [open, setOpen] = useState(false)
  const selected = TYPE_OPTIONS.find((option) => option.value === value) ?? TYPE_OPTIONS[0]

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <MetaFilledPill
          label={selected.label}
          aria-label="Change classification"
          disabled={disabled}
        />
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        side="bottom"
        sideOffset={8}
        aria-label="Choose classification"
        className="z-[60] w-[220px] overflow-hidden pt-1 pb-1"
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
      >
        {TYPE_OPTIONS.map((option) => (
          <VestrySelectionMenuOption
            key={option.value}
            icon={
              <HugeiconsIcon
                icon={option.icon}
                size={15}
                strokeWidth={1.7}
                className="text-zinc-500"
                aria-hidden
              />
            }
            label={option.label}
            selected={option.value === value}
            onSelect={() => {
              onValueChange(option.value)
              setOpen(false)
            }}
          />
        ))}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

/**
 * Account-detail sidebar that reuses the CSV review detail chrome
 * (`TransactionReviewDetailShell` + property / category sections).
 */
export function AccountTransactionDetailSidebar({
  transaction,
  categoryOptions,
  reduceMotion = false,
}: {
  transaction: TransactionResponse | null
  categoryOptions: CategoryRecord[]
  reduceMotion?: boolean
}) {
  const updateTransaction = useUpdateTransaction()
  const deleteTransaction = useDeleteTransaction()
  const pending = updateTransaction.isPending || deleteTransaction.isPending
  const readOnly = transaction ? isBalanceReconciliationTransaction(transaction) : false
  const accountingReadOnly = readOnly || Boolean(transaction?.subscription_id)
  const { data: accountsRes } = useListAccountsAccountsGet()

  const ledgerAccounts = useMemo((): AccountAssignmentLedgerAccount[] | null => {
    if (!accountsRes) return null
    return (accountsRes.data ?? []).map((account) => ({
      id: account.id,
      name: account.name,
      card_last4: account.card_last4,
      card_network: account.card_network,
      currency_code: account.currency_code,
      current_balance: account.current_balance,
    }))
  }, [accountsRes])

  const accountById = useMemo(() => {
    const map = new Map<string, AccountAssignmentLedgerAccount>()
    for (const account of ledgerAccounts ?? []) map.set(account.id, account)
    return map
  }, [ledgerAccounts])

  const transfer = transaction?.type === 'transfer'
  const transactionType: TransactionType | null =
    transaction &&
    (transaction.type === 'expense' ||
      transaction.type === 'income' ||
      transaction.type === 'transfer')
      ? transaction.type
      : null

  const categoryPath = useMemo(
    () => (transaction ? categoryPathFromTransaction(transaction) : null),
    [transaction]
  )
  const categoryName =
    categoryPath?.at(-1) || transaction?.category_name || transaction?.category || null

  if (!transaction) {
    return (
      <TransactionReviewDetailEmpty
        title="No transaction selected"
        description="Select a row to review details."
      />
    )
  }

  const sourceMeta = transaction.source_account_id
    ? (accountById.get(transaction.source_account_id) ?? null)
    : null
  const destinationMeta = transaction.destination_account_id
    ? (accountById.get(transaction.destination_account_id) ?? null)
    : null

  const crossCurrencyTransfer = Boolean(
    transfer &&
      transaction.original_amount != null &&
      transaction.original_currency &&
      transaction.settled_amount != null &&
      transaction.settled_currency &&
      transaction.original_currency.toUpperCase() !== transaction.settled_currency.toUpperCase()
  )

  const assignCategory = async (categoryId: string) => {
    if (readOnly) return
    const category = categoryOptions.find((item) => item.id === categoryId)
    if (!category) return
    try {
      await updateTransaction.mutateAsync({
        id: transaction.id,
        category_id: category.id,
      })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update category.')
    }
  }

  const assignAccount = async (
    field: 'source' | 'destination',
    option: { id: string; name: string }
  ) => {
    if (accountingReadOnly) return
    const nextSource = field === 'source' ? option.id : (transaction.source_account_id ?? option.id)
    const nextDestination =
      field === 'destination' ? option.id : (transaction.destination_account_id ?? null)
    if (!nextSource) return
    try {
      await updateTransaction.mutateAsync({
        id: transaction.id,
        ...buildUpdateBase(transaction),
        source_account_id: nextSource,
        destination_account_id: nextDestination,
      })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update account.')
    }
  }

  const assignDate = async (nextDate: string) => {
    if (accountingReadOnly || !nextDate || nextDate === transaction.date) return
    const sourceId = transaction.source_account_id || primaryAccountId(transaction)
    if (!sourceId) return
    try {
      await updateTransaction.mutateAsync({
        id: transaction.id,
        ...buildUpdateBase(transaction),
        source_account_id: sourceId,
        date: nextDate,
      })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update date.')
    }
  }

  const assignAmount = async (nextAmount: number, nextCurrency: string) => {
    if (accountingReadOnly) return
    const sourceId = transaction.source_account_id || primaryAccountId(transaction)
    if (!sourceId) return
    try {
      await updateTransaction.mutateAsync({
        id: transaction.id,
        ...buildUpdateBase(transaction),
        source_account_id: sourceId,
        amount: nextAmount,
        currency: nextCurrency,
        entry_kind: sourceLinkedEntryKind(transaction),
        original_amount: nextAmount,
        original_currency: nextCurrency,
        settled_amount: null,
        settled_currency: null,
        executed_fx_rate: null,
        fx_fee_amount: null,
        fx_fee_currency: null,
        fx_rate_source: null,
      })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update amount.')
    }
  }

  const assignTransferAmounts = async (patch: {
    original_amount: number
    original_currency: string
    settled_amount: number
    settled_currency: string
  }) => {
    if (accountingReadOnly || !transaction.source_account_id) return
    try {
      await updateTransaction.mutateAsync({
        id: transaction.id,
        ...buildUpdateBase(transaction),
        source_account_id: transaction.source_account_id,
        amount: patch.original_amount,
        currency: patch.original_currency,
        original_amount: patch.original_amount,
        original_currency: patch.original_currency,
        settled_amount: patch.settled_amount,
        settled_currency: patch.settled_currency,
      })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update amount.')
    }
  }

  const assignType = async (nextType: TransactionType) => {
    if (accountingReadOnly || !transactionType || nextType === transactionType) return
    const accounts = accountsForTypeChange(transaction, nextType)
    if (!accounts) {
      toast.error(
        nextType === 'transfer'
          ? 'Set both accounts before switching to Transfer.'
          : 'Could not update classification.'
      )
      return
    }

    let nextCategoryId: string | null = transaction.category_id ?? null
    if (nextType === 'transfer') {
      nextCategoryId = null
    } else if (nextCategoryId) {
      const category = categoryOptions.find((item) => item.id === nextCategoryId)
      if (!category || category.type !== nextType) nextCategoryId = null
    }

    try {
      await updateTransaction.mutateAsync({
        id: transaction.id,
        ...buildUpdateBase(transaction),
        type: nextType,
        source_account_id: accounts.source_account_id,
        destination_account_id: accounts.destination_account_id,
        category_id: nextCategoryId,
      })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update classification.')
    }
  }

  const primaryAccountName =
    transaction.type === 'income'
      ? transaction.destination_account || transaction.source_account
      : transaction.source_account || transaction.destination_account
  const primaryMeta = (() => {
    const id = primaryAccountId(transaction)
    return id ? (accountById.get(id) ?? null) : null
  })()

  const amountSign =
    transaction.type === 'expense' ? '−' : transaction.type === 'income' ? '+' : undefined

  return (
    <TransactionReviewDetailShell
      itemKey={transaction.id}
      reduceMotion={reduceMotion}
      summaryTestId="account-transaction-detail-summary"
      headerStart={
        <h2 className="min-w-0 text-pretty break-words text-[15px] font-medium leading-5 tracking-[-0.015em] text-zinc-950 [overflow-wrap:anywhere]">
          {transaction.description?.trim() ||
            (readOnly ? 'Balance reconciliation' : 'Untitled transaction')}
        </h2>
      }
      headerEnd={
        readOnly || transaction.subscription_id ? (
          <button
            type="button"
            aria-label="Delete transaction"
            title="Delete transaction"
            disabled={pending}
            className="inline-flex size-6 items-center justify-center rounded-md text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-900 disabled:opacity-40"
            onClick={async () => {
              if (!confirm('Delete this transaction?')) return
              try {
                await deleteTransaction.mutateAsync(transaction.id)
                toast.success('Transaction deleted.')
              } catch (error) {
                toast.error(
                  error instanceof Error ? error.message : 'Could not delete transaction.'
                )
              }
            }}
          >
            <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.7} aria-hidden />
          </button>
        ) : null
      }
    >
      <ReviewDetailSection id="account-tx-properties-title" title="Properties">
        <dl className="space-y-0.5">
          <DetailPropertyRow
            label={transfer ? 'Amounts' : 'Amount'}
            icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          >
            {crossCurrencyTransfer ? (
              <span className="flex w-full min-w-0 items-center gap-2 tabular-nums">
                <MoneyValuePill
                  amount={transaction.original_amount ?? transaction.amount}
                  currency={transaction.original_currency || transaction.currency}
                  disabled={pending || accountingReadOnly}
                  ariaLabel="Edit original amount"
                  onSave={async (nextAmount, nextCurrency) => {
                    await assignTransferAmounts({
                      original_amount: nextAmount,
                      original_currency: nextCurrency,
                      settled_amount: Math.abs(transaction.settled_amount ?? nextAmount),
                      settled_currency: transaction.settled_currency || nextCurrency,
                    })
                  }}
                />
                <HugeiconsIcon
                  icon={ArrowLeftRightIcon}
                  size={12}
                  strokeWidth={1.7}
                  className="shrink-0 text-zinc-400"
                  aria-hidden
                />
                <MoneyValuePill
                  amount={transaction.settled_amount ?? transaction.amount}
                  currency={transaction.settled_currency || transaction.currency}
                  disabled={pending || accountingReadOnly}
                  ariaLabel="Edit settled amount"
                  onSave={async (nextAmount, nextCurrency) => {
                    await assignTransferAmounts({
                      original_amount: Math.abs(transaction.original_amount ?? transaction.amount),
                      original_currency: transaction.original_currency || transaction.currency,
                      settled_amount: nextAmount,
                      settled_currency: nextCurrency,
                    })
                  }}
                />
              </span>
            ) : (
              <MoneyValuePill
                amount={transaction.amount}
                currency={transaction.currency}
                sign={amountSign}
                disabled={pending || accountingReadOnly}
                ariaLabel="Edit amount"
                onSave={assignAmount}
              />
            )}
          </DetailPropertyRow>
          <DetailPropertyRow
            label="Date"
            icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
          >
            <DatePickerChip
              value={transaction.date}
              disabled={pending || accountingReadOnly}
              onValueChange={(nextDate) => {
                void assignDate(nextDate)
              }}
              trigger={
                <MetaFilledPill
                  label={formatDetailDate(transaction.date)}
                  aria-label="Change date"
                  disabled={pending || accountingReadOnly}
                />
              }
            />
          </DetailPropertyRow>
          <DetailPropertyRow
            label={transfer ? 'Accounts' : 'Account'}
            icon={<HugeiconsIcon icon={WalletCardsIcon} size={14} strokeWidth={1.7} />}
          >
            {transfer ? (
              <span className="flex w-full min-w-0 items-center gap-2">
                <AccountAssignmentPicker
                  label={transaction.source_account?.trim() || 'Add account'}
                  filled={Boolean(transaction.source_account?.trim())}
                  account={
                    sourceMeta ??
                    (transaction.source_account ? { name: transaction.source_account } : null)
                  }
                  ariaLabel="Change source account"
                  disabled={pending || accountingReadOnly}
                  accounts={ledgerAccounts}
                  disabledAccountId={transaction.destination_account_id}
                  onSelect={(option) => void assignAccount('source', option)}
                />
                <HugeiconsIcon
                  icon={ArrowLeftRightIcon}
                  size={12}
                  strokeWidth={1.7}
                  className="shrink-0 text-zinc-400"
                  aria-hidden
                />
                <AccountAssignmentPicker
                  label={transaction.destination_account?.trim() || 'Add account'}
                  filled={Boolean(transaction.destination_account?.trim())}
                  account={
                    destinationMeta ??
                    (transaction.destination_account
                      ? { name: transaction.destination_account }
                      : null)
                  }
                  ariaLabel="Change destination account"
                  disabled={pending || accountingReadOnly}
                  accounts={ledgerAccounts}
                  disabledAccountId={transaction.source_account_id}
                  onSelect={(option) => void assignAccount('destination', option)}
                />
              </span>
            ) : (
              <AccountAssignmentPicker
                label={primaryAccountName?.trim() || 'Add account'}
                filled={Boolean(primaryAccountName?.trim())}
                account={primaryMeta ?? (primaryAccountName ? { name: primaryAccountName } : null)}
                ariaLabel="Change account"
                disabled={pending || accountingReadOnly}
                accounts={ledgerAccounts}
                onSelect={(option) =>
                  void assignAccount(
                    transaction.type === 'income' ? 'destination' : 'source',
                    option
                  )
                }
              />
            )}
          </DetailPropertyRow>
          <DetailPropertyRow
            label="Classification"
            icon={<HugeiconsIcon icon={HashtagIcon} size={14} strokeWidth={1.7} />}
          >
            {transactionType ? (
              <ClassificationPicker
                value={transactionType}
                disabled={pending || accountingReadOnly}
                onValueChange={(nextType) => {
                  void assignType(nextType)
                }}
              />
            ) : (
              <span className="inline-flex h-6 items-center rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] font-medium text-zinc-700">
                —
              </span>
            )}
          </DetailPropertyRow>
        </dl>
      </ReviewDetailSection>

      {!transfer ? (
        <ReviewDetailSection id="account-tx-category-title" title="Category" className="mt-8">
          {categoryName ? (
            <CategoryPathPreview
              category={{ name: categoryName, path: categoryPath }}
              leafSlot={
                <CategoryPicker
                  value={transaction.category_id ?? ''}
                  categories={categoryOptions}
                  allowClear={false}
                  disabled={pending || readOnly}
                  onValueChange={(categoryId) => {
                    void assignCategory(categoryId)
                  }}
                  trigger={
                    <MetaFilledPill
                      label={categoryName}
                      leading={
                        <span className="flex size-4 shrink-0 items-center justify-center">
                          <CategoryTreeMarker color={defaultColorForName(categoryName)} />
                        </span>
                      }
                      aria-label="Change category"
                      disabled={pending || readOnly}
                    />
                  }
                />
              }
            />
          ) : (
            <div className="flex min-h-7 items-center gap-2 px-1">
              <CategoryPicker
                value=""
                categories={categoryOptions}
                allowClear={false}
                disabled={pending || readOnly}
                onValueChange={(categoryId) => {
                  void assignCategory(categoryId)
                }}
                trigger={
                  <DashedAddPill
                    label="Add category"
                    aria-label="Set category"
                    disabled={pending || readOnly}
                  />
                }
              />
            </div>
          )}
        </ReviewDetailSection>
      ) : null}
    </TransactionReviewDetailShell>
  )
}
