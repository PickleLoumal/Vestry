import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import { ArrowLeftRightIcon } from '@/components/common/sharpArrowIcons'
import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { BalanceScaleIcon, Calendar03Icon, Coins01Icon } from '@hugeicons/core-free-icons'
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
interface InstallmentProgress {
  current: number
  total: number
}

function resolveInstallmentProgress(
  transaction: Pick<TransactionResponse, 'installment_kind' | 'installment_payment_number' | 'installment_payments_total'>
): InstallmentProgress | null {
  if (
    transaction.installment_kind !== 'charge' &&
    transaction.installment_kind !== 'fee'
  ) {
    return null
  }

  const current = transaction.installment_payment_number
  const total = transaction.installment_payments_total
  if (current == null || total == null || !Number.isInteger(current) || !Number.isInteger(total) || current <= 0 || total <= 0) {
    return null
  }

  return { current, total }
}

interface TransactionCardProps {
  transaction: TransactionResponse
  categoryColor?: string | null
  accountsById?: ReadonlyMap<string, TransactionAccountMeta>
  onEdit?: (transaction: TransactionResponse) => void
  className?: string
}

type TransactionAccountMeta = Pick<AccountOption, 'name' | 'card_network' | 'card_last4'> & {
  system_purpose?: string | null
}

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
        kind: 'installment' | 'installment_fee' | 'installment_adjustment' | 'reconciliation' | 'transfer'
        className: string
      }
    | undefined
  if (transaction.installment_kind === 'charge' || kind === 'installment_charge') {
    specialMark = {
      icon: Calendar03Icon,
      kind: 'installment',
      className: 'bg-[#F3EFF7] text-[#766887]',
    }
  } else if (transaction.installment_kind === 'fee') {
    specialMark = {
      icon: Coins01Icon,
      kind: 'installment_fee',
      className: 'bg-[#EEF3F6] text-[#4B6F86]',
    }
  } else if (transaction.installment_kind === 'adjustment') {
    specialMark = {
      icon: BalanceScaleIcon,
      kind: 'installment_adjustment',
      className: 'bg-[#EEF2F8] text-[#506B95]',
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
        role="img"
        aria-label={specialMark.kind.replaceAll('_', ' ')}
        title={specialMark.kind.replaceAll('_', ' ')}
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
  accountId,
  fallback,
}: {
  account?: TransactionAccountMeta
  accountId?: string | null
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
      leading={
        <AccountCardThumbnail
          account={{
            id: accountId ?? '',
            name: accountName,
            card_network: account?.card_network ?? null,
          }}
          width={20}
        />
      }
      variant="account"
      size="sm"
      className="max-w-[12rem] overflow-visible border-zinc-200/70 bg-transparent"
      textClassName="max-w-[8rem]"
    />
  )
}

/**
 * One journal line in the statement-activity language: flat rows,
 * tabular numbers,
 * the sign — not colour — carries direction. Row click edits; quiet inline
 * actions surface on hover.
 */
export const TransactionCard = memo(function TransactionCard({
  transaction,
  categoryColor,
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
  const systemEntryUsesDestination =
    sourceAccount?.system_purpose === 'reconciliation_contra' ||
    sourceAccount?.system_purpose === 'installment_adjustment_contra' ||
    (!sourceAccount && /^(Reconciliation|Installment Adjustment) · /.test(transaction.source_account ?? ''))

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

      {/* Transaction identity and metadata share one line. */}
      <div className="flex min-w-0 flex-1 items-center gap-3">
        <div
          className={cn(
            'min-w-0 max-w-[45%] shrink text-[13px] font-medium leading-snug',
            installmentProgress || subscriptionId ? 'flex items-center gap-1.5' : 'truncate',
            readOnly ? 'text-zinc-500' : 'text-zinc-900'
          )}
        >
          {installmentProgress ? (
            <>
              <span className="min-w-0 truncate">{transaction.description}</span>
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
          className="vestry-type-small flex min-w-0 flex-1 items-center gap-3 whitespace-nowrap text-zinc-400"
          data-transaction-meta
        >
          {categoryLabel ? (
            <span
              className="inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-full border border-zinc-200/70 bg-transparent px-2.5 py-0.5 text-[12px] font-medium leading-4 text-zinc-600"
              title={categoryLabel}
              data-transaction-category-pill
            >
              <span
                aria-hidden
                className="size-1.5 shrink-0 rounded-full"
                style={{
                  backgroundColor: categoryColor || defaultColorForName(categoryMeta?.child ?? categoryMeta?.parent ?? categoryLabel),
                }}
              />
              <span className="min-w-0 truncate">{categoryLabel}</span>
            </span>
          ) : null}
          {readOnly || transaction.installment_kind === 'adjustment' ? (
            <TransactionAccountPill
              account={systemEntryUsesDestination ? destinationAccount : sourceAccount}
              accountId={systemEntryUsesDestination ? transaction.destination_account_id : transaction.source_account_id}
              fallback={systemEntryUsesDestination ? transaction.destination_account : transaction.source_account}
            />
          ) : type === 'transfer' && (hasSourceAccount || hasDestinationAccount) ? (
            <span className="flex min-w-0 items-center gap-1.5">
              <TransactionAccountPill
                account={sourceAccount}
                accountId={transaction.source_account_id}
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
                  accountId={transaction.destination_account_id}
                  fallback={transaction.destination_account}
                />
              ) : (
                <span className="truncate">{'\u2014'}</span>
              )}
            </span>
          ) : hasSourceAccount ? (
            <TransactionAccountPill
              account={sourceAccount}
              accountId={transaction.source_account_id}
              fallback={transaction.source_account}
            />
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
        <div className="flex items-center gap-2 whitespace-nowrap tabular-nums">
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
            <Tooltip>
              <TooltipTrigger asChild>
                <span
                  tabIndex={0}
                  aria-label={`Original amount in ${originalCurrency}`}
                  className="inline-flex cursor-help items-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
                >
                  <CurrencyFlag code={originalCurrency} variant="small" appearance="picker" className="size-3" />
                </span>
              </TooltipTrigger>
              <TooltipContent
                side="top"
                className="flex items-center gap-1.5 rounded-lg border border-zinc-200/80 bg-white px-2.5 py-1.5 text-[12px] font-normal leading-none text-zinc-900 shadow-[0_6px_18px_-10px_rgba(0,0,0,0.24),0_1px_5px_-3px_rgba(0,0,0,0.16)]"
              >
                <CurrencyFlag code={originalCurrency} variant="small" appearance="picker" className="size-3" />
                <MoneyParts
                  amount={originalAmount}
                  currency={originalCurrency}
                  options={TX_LIST_DECIMALS}
                />
              </TooltipContent>
            </Tooltip>
          ) : null}
        </div>
      </div>
    </div>
  )
})
