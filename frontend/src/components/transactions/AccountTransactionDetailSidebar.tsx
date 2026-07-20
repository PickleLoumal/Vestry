import {
  AccountAssignmentPicker,
  type AccountAssignmentLedgerAccount,
} from '@/components/accounts/AccountAssignmentPicker'
import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowLeftRightIcon } from '@/components/common/sharpArrowIcons'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import {
  CategoryPathPreview,
  DashedAddPill,
  DetailPropertyRow,
  MetaFilledPill,
  ReviewDetailSection,
  TransactionReviewDetailEmpty,
  TransactionReviewDetailShell,
} from '@/components/transactions/review-detail'
import { useUpdateTransaction } from '@/components/transactions/api'
import { splitCategoryPath } from '@/components/transactions/categoryUi'
import type { TransactionResponse, TransactionType } from '@/components/transactions/types'
import { isBalanceReconciliationTransaction } from '@/components/transactions/types'
import { defaultColorForName } from '@/features/categories/categoryTree'
import type { CategoryRecord } from '@/features/categories/types'
import { cn } from '@/lib/utils'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import {
  Calendar03Icon,
  Cash01Icon,
  HashtagIcon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo } from 'react'
import { toast } from 'sonner'

const TYPE_LABEL: Record<TransactionType, string> = {
  expense: 'Expense',
  income: 'Income',
  transfer: 'Transfer',
}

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
  const type =
    transaction.type === 'expense' ||
    transaction.type === 'income' ||
    transaction.type === 'transfer'
      ? transaction.type
      : ('expense' as const)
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
  const pending = updateTransaction.isPending
  const readOnly = transaction ? isBalanceReconciliationTransaction(transaction) : false
  const { data: accountsRes } = useListAccountsAccountsGet()

  const ledgerAccounts = useMemo((): AccountAssignmentLedgerAccount[] | null => {
    if (!accountsRes || !('data' in accountsRes) || !Array.isArray(accountsRes.data)) return null
    return accountsRes.data.map((account) => ({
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
  const typeLabel =
    transaction &&
    (transaction.type === 'expense' ||
      transaction.type === 'income' ||
      transaction.type === 'transfer')
      ? TYPE_LABEL[transaction.type]
      : '—'

  const categoryPath = useMemo(
    () => (transaction ? categoryPathFromTransaction(transaction) : null),
    [transaction]
  )
  const categoryName =
    categoryPath?.at(-1) ||
    transaction?.category_name ||
    transaction?.category ||
    null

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

  const assignCategory = async (categoryId: string) => {
    if (readOnly || !transaction.source_account_id) return
    const category = categoryOptions.find((item) => item.id === categoryId)
    if (!category) return
    try {
      await updateTransaction.mutateAsync({
        id: transaction.id,
        ...buildUpdateBase(transaction),
        source_account_id: transaction.source_account_id,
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
    if (readOnly) return
    const nextSource =
      field === 'source' ? option.id : (transaction.source_account_id ?? option.id)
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

  const primaryAccountId =
    transaction.type === 'income'
      ? transaction.destination_account_id
      : transaction.source_account_id
  const primaryAccountName =
    transaction.type === 'income'
      ? transaction.destination_account || transaction.source_account
      : transaction.source_account || transaction.destination_account
  const primaryMeta = primaryAccountId ? (accountById.get(primaryAccountId) ?? null) : null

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
    >
      <ReviewDetailSection id="account-tx-properties-title" title="Properties">
        <dl className="space-y-0.5">
          <DetailPropertyRow
            label={transfer ? 'Amounts' : 'Amount'}
            icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          >
            {transfer &&
            transaction.original_amount != null &&
            transaction.original_currency &&
            transaction.settled_amount != null &&
            transaction.settled_currency &&
            transaction.original_currency.toUpperCase() !==
              transaction.settled_currency.toUpperCase() ? (
              <span className="flex w-full min-w-0 items-center gap-2 tabular-nums">
                <MoneyParts
                  amount={Math.abs(transaction.original_amount)}
                  currency={transaction.original_currency}
                  options={currencyMoneyOptions(transaction.original_currency)}
                />
                <HugeiconsIcon
                  icon={ArrowLeftRightIcon}
                  size={12}
                  strokeWidth={1.7}
                  className="shrink-0 text-zinc-400"
                  aria-hidden
                />
                <MoneyParts
                  amount={Math.abs(transaction.settled_amount)}
                  currency={transaction.settled_currency}
                  options={currencyMoneyOptions(transaction.settled_currency)}
                />
              </span>
            ) : (
              <MoneyParts
                amount={transaction.amount}
                currency={transaction.currency}
                sign={
                  transaction.type === 'expense'
                    ? '−'
                    : transaction.type === 'income'
                      ? '+'
                      : undefined
                }
                options={currencyMoneyOptions(transaction.currency)}
              />
            )}
          </DetailPropertyRow>
          <DetailPropertyRow
            label="Date"
            icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
          >
            {formatDetailDate(transaction.date)}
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
                  leading={
                    <AccountNetworkMark
                      account={
                        sourceMeta ??
                        (transaction.source_account
                          ? { name: transaction.source_account }
                          : null)
                      }
                    />
                  }
                  meta={formatMaskedCardLast4(sourceMeta?.card_last4)}
                  ariaLabel="Change source account"
                  disabled={pending || readOnly}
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
                  leading={
                    <AccountNetworkMark
                      account={
                        destinationMeta ??
                        (transaction.destination_account
                          ? { name: transaction.destination_account }
                          : null)
                      }
                    />
                  }
                  meta={formatMaskedCardLast4(destinationMeta?.card_last4)}
                  ariaLabel="Change destination account"
                  disabled={pending || readOnly}
                  accounts={ledgerAccounts}
                  disabledAccountId={transaction.source_account_id}
                  onSelect={(option) => void assignAccount('destination', option)}
                />
              </span>
            ) : (
              <AccountAssignmentPicker
                label={primaryAccountName?.trim() || 'Add account'}
                filled={Boolean(primaryAccountName?.trim())}
                leading={
                  <AccountNetworkMark
                    account={
                      primaryMeta ??
                      (primaryAccountName ? { name: primaryAccountName } : null)
                    }
                  />
                }
                meta={formatMaskedCardLast4(primaryMeta?.card_last4)}
                ariaLabel="Change account"
                disabled={pending || readOnly}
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
            <span
              className={cn(
                'inline-flex h-6 items-center rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] font-medium text-zinc-700'
              )}
            >
              {typeLabel}
            </span>
          </DetailPropertyRow>
        </dl>
      </ReviewDetailSection>

      {!transfer ? (
        <ReviewDetailSection
          id="account-tx-category-title"
          title="Category"
          className="mt-8"
        >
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
