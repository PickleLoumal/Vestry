import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import { ArrowLeftRightIcon } from '@/components/common/sharpArrowIcons'
import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import { BalanceScaleIcon, Calendar03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { Pencil, Trash2 } from 'lucide-react'
import { type KeyboardEvent, memo } from 'react'
import { toast } from 'sonner'
import { cn } from '../../lib/utils'
import { MoneyParts } from '../common/MoneyParts'
import { RecurringChargeCount } from '../subscriptions/RecurringChargeCount'
import { SubscriptionBrandMark } from '../subscriptions/SubscriptionBrandMark'
import { useSubscriptionYearChargeCount } from '../subscriptions/ledger'
import { useDeleteTransaction } from './api'
import { resolveCategoryIcon } from './categoryResolve'
import { CATEGORY_ICON_DISPLAY, splitCategoryPath } from './categoryUi'
import {
  type AccountOption,
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from './types'

const TX_LIST_DECIMALS = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

const SUBSCRIPTION_DESCRIPTION_PREFIX = /^subscription:\s*/i
const INSTALLMENT_DESCRIPTION_PATTERN =
  /^(Installment(?: fee)?:\s*.+?)\s+\((\d+)\s*\/\s*(\d+)\)\s*$/i

interface InstallmentProgress {
  label: string
  current: number
  total: number
}

function resolveInstallmentProgress(
  transaction: Pick<TransactionResponse, 'description' | 'entry_kind'>
): InstallmentProgress | null {
  if (
    transaction.entry_kind !== 'installment_charge' &&
    transaction.entry_kind !== 'installment_adjustment' &&
    !(transaction.entry_kind === 'adjustment' && /^Installment fee:/i.test(transaction.description))
  ) {
    return null
  }

  const match = transaction.description.match(INSTALLMENT_DESCRIPTION_PATTERN)
  if (!match) return null

  const current = Number(match[2])
  const total = Number(match[3])
  if (!Number.isFinite(current) || !Number.isFinite(total) || current < 0 || total <= 0) {
    return null
  }

  return { label: match[1], current, total }
}

interface TransactionCardProps {
  transaction: TransactionResponse
  accountsById?: ReadonlyMap<string, TransactionAccountMeta>
  onEdit?: (transaction: TransactionResponse) => void
  className?: string
}

type TransactionAccountMeta = Pick<AccountOption, 'name' | 'card_network' | 'card_last4'>

function SubscriptionYearChargeCount({ subscriptionId }: { subscriptionId: string }) {
  const count = useSubscriptionYearChargeCount(subscriptionId)
  if (count === null) return null
  return (
    <RecurringChargeCount
      count={count}
      label={`${count} recurring ${count === 1 ? 'charge' : 'charges'} this year`}
    />
  )
}

/**
 * Leading mark — the row's identity at a glance:
 * subscription charges show the vendor brand icon, installments a schedule glyph,
 * transfers the exchange glyph, reconciliations a scale; everything else falls
 * back to its category icon. Category marks use the journal's muted steel-blue
 * rounded-square identity surface; special journal marks use the same geometry
 * with their own restrained semantic tones.
 */
function TransactionMark({ transaction }: { transaction: TransactionResponse }) {
  const kind = transaction.entry_kind ?? ''
  const type = transaction.type

  if (kind === 'subscription_charge') {
    const vendorName =
      transaction.subscription_name ??
      (transaction.description ?? '').replace(SUBSCRIPTION_DESCRIPTION_PREFIX, '')
    return (
      <SubscriptionBrandMark
        name={vendorName || 'Subscription'}
        sourceUrl={transaction.subscription_source_url}
        iconUrl={transaction.subscription_icon_url}
        size="sm"
      />
    )
  }

  let specialMark:
    | {
        icon: IconSvgElement
        kind: 'installment' | 'reconciliation' | 'transfer'
        className: string
      }
    | undefined
  if (kind === 'installment_charge' || kind === 'installment_adjustment') {
    specialMark = {
      icon: Calendar03Icon,
      kind: 'installment',
      className: 'bg-[#F3EFF7] text-[#766887]',
    }
  } else if (kind === 'reconciliation') {
    specialMark = {
      icon: BalanceScaleIcon,
      kind: 'reconciliation',
      className: 'bg-[#F3F1EA] text-[#7A6E4F]',
    }
  } else if (type === 'transfer' || kind === 'fx_exchange') {
    specialMark = {
      icon: ArrowLeftRightIcon,
      kind: 'transfer',
      className: 'bg-[#EEF2F8] text-[#506B95]',
    }
  }

  if (specialMark) {
    return (
      <span
        data-transaction-special-mark={specialMark.kind}
        className={cn(
          'flex size-6 shrink-0 items-center justify-center rounded-md',
          specialMark.className
        )}
        aria-hidden
      >
        <HugeiconsIcon icon={specialMark.icon} size={12} strokeWidth={1.7} />
      </span>
    )
  }

  const categoryDisplay =
    transaction.category_path ?? transaction.category_name ?? transaction.category
  const categoryMeta = splitCategoryPath(categoryDisplay)
  const CategoryIcon = resolveCategoryIcon({
    iconKey: transaction.category_icon_key,
    label: categoryMeta?.parent,
  })
  return (
    <span
      data-transaction-category-mark
      className="flex size-6 shrink-0 items-center justify-center rounded-md bg-[#EEF3F6]"
      aria-hidden
    >
      <CategoryIcon {...CATEGORY_ICON_DISPLAY} size={12} className="text-[#4B6F86]" />
    </span>
  )
}

function TransactionAccountPill({
  account,
  fallback,
}: {
  account?: TransactionAccountMeta
  fallback?: string | null
}) {
  const accountName = account?.name?.trim() || fallback?.trim()
  if (!accountName) return null

  return (
    <AccountCardPill
      value={accountName}
      accountName={accountName}
      cardLast4={account?.card_last4}
      network={account?.card_network}
      variant="account"
      size="xs"
      className="max-w-[11rem] border-transparent bg-zinc-50/80"
      textClassName="max-w-[7rem]"
    />
  )
}

/**
 * One journal line in the statement-activity language: flat hairline rows
 * (separation owned by the parent `divide-y`), grayscale, tabular numbers,
 * the sign — not colour — carries direction. Row click edits; quiet inline
 * actions surface on hover.
 */
export const TransactionCard = memo(function TransactionCard({
  transaction,
  accountsById,
  onEdit,
  className,
}: TransactionCardProps) {
  const deleteTransaction = useDeleteTransaction()
  const readOnly = isBalanceReconciliationTransaction(transaction)
  const canEdit = !readOnly && Boolean(onEdit)
  const categoryDisplay =
    transaction.category_path ?? transaction.category_name ?? transaction.category
  const categoryMeta = splitCategoryPath(categoryDisplay)
  const categoryLabel = categoryMeta
    ? [categoryMeta.parent, categoryMeta.child].filter(Boolean).join(' \u00b7 ')
    : null
  const visibleTags = (transaction.tags ?? []).filter(Boolean)
  const installmentProgress = resolveInstallmentProgress(transaction)
  const subscriptionId =
    transaction.entry_kind === 'subscription_charge' ? transaction.subscription_id : null

  const type = transaction.type as 'expense' | 'income' | 'transfer'
  const sourceAccount = transaction.source_account_id
    ? accountsById?.get(transaction.source_account_id)
    : undefined
  const destinationAccount = transaction.destination_account_id
    ? accountsById?.get(transaction.destination_account_id)
    : undefined
  const hasSourceAccount = Boolean(sourceAccount?.name || transaction.source_account)
  const hasDestinationAccount = Boolean(destinationAccount?.name || transaction.destination_account)

  const handleDelete = async () => {
    if (!confirm('Delete this transaction?')) return

    try {
      await deleteTransaction.mutateAsync(transaction.id)
      toast.success('删除成功', {
        description: transaction.description,
      })
    } catch (error) {
      console.error('Failed to delete transaction:', error)
      toast.error(error instanceof Error ? error.message : '删除失败，请重试。')
    }
  }

  const reportingCurrency = transaction.reporting_currency ?? transaction.currency
  const reportingAmount =
    typeof transaction.amount_base === 'number' && Number.isFinite(transaction.amount_base)
      ? transaction.amount_base
      : transaction.amount
  const originalAmount = transaction.original_amount ?? transaction.amount
  const originalCurrency = transaction.original_currency ?? transaction.currency

  const amountSign = type === 'expense' ? '\u2212' : type === 'income' ? '+' : ''
  const shouldShowOriginalAmount =
    originalCurrency.toUpperCase() !== reportingCurrency.toUpperCase()
  const handleOpenEdit = () => {
    if (canEdit) onEdit?.(transaction)
  }
  const handleOpenEditKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!canEdit || (event.key !== 'Enter' && event.key !== ' ')) return
    event.preventDefault()
    onEdit?.(transaction)
  }

  return (
    <div
      role={canEdit ? 'button' : undefined}
      tabIndex={canEdit ? 0 : undefined}
      className={cn(
        'group flex items-center gap-3 py-3.5 transition-colors',
        canEdit ? 'cursor-pointer' : 'cursor-default',
        className
      )}
      onClick={handleOpenEdit}
      onKeyDown={handleOpenEditKeyDown}
    >
      <TransactionMark transaction={transaction} />

      {/* Description, then category · account meta line */}
      <div className="min-w-0 flex-1">
        <div
          className={cn(
            'min-w-0 text-[13px] font-normal leading-snug',
            installmentProgress || subscriptionId ? 'flex items-center gap-1.5' : 'truncate',
            readOnly ? 'text-zinc-500' : 'text-zinc-900'
          )}
        >
          {installmentProgress ? (
            <>
              <span className="min-w-0 truncate">{installmentProgress.label}</span>
              <span
                aria-label={`Installment progress: ${installmentProgress.current} of ${installmentProgress.total}`}
                className="inline-flex shrink-0 items-center gap-1 text-[11px] tabular-nums text-zinc-500"
                data-installment-progress
              >
                <InstallmentProgressRing
                  current={installmentProgress.current}
                  total={installmentProgress.total}
                />
                <span>
                  {installmentProgress.current}/{installmentProgress.total}
                </span>
              </span>
            </>
          ) : subscriptionId ? (
            <>
              <span className="min-w-0 truncate">
                {transaction.description || transaction.subscription_name || '\u2014'}
              </span>
              <SubscriptionYearChargeCount subscriptionId={subscriptionId} />
            </>
          ) : (
            transaction.description || (readOnly ? 'Balance reconciliation' : '\u2014')
          )}
        </div>
        <div
          className="vestry-type-small mt-1 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-zinc-400"
          data-transaction-meta
        >
          {categoryLabel ? <span className="truncate">{categoryLabel}</span> : null}
          {type === 'transfer' && (hasSourceAccount || hasDestinationAccount) ? (
            <span className="flex min-w-0 items-center gap-1.5">
              <TransactionAccountPill
                account={sourceAccount}
                fallback={transaction.source_account}
              />
              <HugeiconsIcon
                icon={ArrowLeftRightIcon}
                className="size-3 shrink-0"
                strokeWidth={1.5}
                aria-hidden
              />
              {hasDestinationAccount ? (
                <TransactionAccountPill
                  account={destinationAccount}
                  fallback={transaction.destination_account}
                />
              ) : (
                <span className="truncate">{'\u2014'}</span>
              )}
            </span>
          ) : hasSourceAccount ? (
            <TransactionAccountPill account={sourceAccount} fallback={transaction.source_account} />
          ) : null}
          {visibleTags.length > 0 ? (
            <span className="flex min-w-0 items-center gap-1.5">
              {visibleTags.slice(0, 3).map((tag) => (
                <span key={tag} className="max-w-[7rem] truncate">
                  #{tag}
                </span>
              ))}
              {visibleTags.length > 3 ? (
                <span className="shrink-0 tabular-nums">+{visibleTags.length - 3}</span>
              ) : null}
            </span>
          ) : null}
        </div>
      </div>

      {/* Quiet hover actions, then signed tabular amount */}
      <div className="flex shrink-0 items-center gap-3">
        {onEdit ? (
          <div className="flex items-center gap-0.5 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100">
            {canEdit ? (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  onEdit?.(transaction)
                }}
                className="inline-flex size-6 items-center justify-center rounded-md text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-900"
                aria-label="Edit transaction"
                title="Edit transaction"
              >
                <Pencil className="size-3" />
              </button>
            ) : null}
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation()
                void handleDelete()
              }}
              disabled={deleteTransaction.isPending}
              className="inline-flex size-6 items-center justify-center rounded-md text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-rose-600 disabled:opacity-40"
              aria-label="Delete transaction"
              title="Delete transaction"
            >
              <Trash2 className="size-3" />
            </button>
          </div>
        ) : null}
        <div className="flex flex-col items-end whitespace-nowrap tabular-nums">
          <span
            className={cn(
              'text-[14px] font-normal tracking-tight',
              readOnly ? 'text-zinc-500' : 'text-zinc-900'
            )}
          >
            <MoneyParts
              amount={reportingAmount}
              currency={reportingCurrency}
              options={TX_LIST_DECIMALS}
              sign={amountSign}
            />
          </span>
          {shouldShowOriginalAmount ? (
            <span className="mt-0.5 inline-flex items-center gap-1.5 text-[10px] text-zinc-400">
              <CurrencyFlag code={originalCurrency} variant="small" className="size-2.5" />
              <MoneyParts
                amount={originalAmount}
                currency={originalCurrency}
                options={TX_LIST_DECIMALS}
              />
            </span>
          ) : null}
        </div>
      </div>
    </div>
  )
})
