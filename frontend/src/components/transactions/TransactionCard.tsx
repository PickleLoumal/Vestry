import { BalanceScaleIcon, Calendar03Icon, Coins01Icon, HashtagIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import {
  TransactionAccountPill,
  TransactionCategoryPill,
  type TransactionAccountMeta,
} from './TransactionMetadataPills'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import { ArrowLeftRightIcon } from '@/components/common/sharpArrowIcons'
import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { VestryIcon } from '@/components/icons/VestryIcon'
import type { VestryIconName } from '@/components/icons/vestryIconCatalog'
import { CategoryIconPreview } from '@/features/categories/categoryIcons'
import { type KeyboardEvent, type ReactNode, memo } from 'react'
import { toast } from 'sonner'
import { cn } from '../../lib/utils'
import { MoneyParts } from '../common/MoneyParts'
import { RecurringChargeCount } from '../subscriptions/RecurringChargeCount'
import { SubscriptionBrandMark } from '../subscriptions/SubscriptionBrandMark'
import { useSubscriptionYearChargeCount } from '../subscriptions/ledger'
import { useDeleteTransaction } from './api'
import { resolveTransactionCategory, type TransactionCategoryRecord, type TransactionCategoryPresentation } from './categoryResolve'
import {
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

export type TransactionMetaField = 'category' | 'source' | 'destination' | 'money' | `tag:${string}`

interface TransactionCardProps {
  transaction: TransactionResponse
  category?: TransactionCategoryRecord | null
  accountsById?: ReadonlyMap<string, TransactionAccountMeta>
  onEdit?: (transaction: TransactionResponse) => void
  layout?: 'default' | 'compact'
  subscriptionChargeCount?: number | null
  renderMetadata?: (field: TransactionMetaField, content: ReactNode) => ReactNode
  className?: string
}



function SubscriptionYearChargeCount({ subscriptionId }: { subscriptionId: string }) {
  const count = useSubscriptionYearChargeCount(subscriptionId)
  return <SubscriptionChargeCount count={count} />
}

function SubscriptionChargeCount({ count }: { count: number | null }) {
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
 * back to its category icon. Vestry marks sit directly on the row surface.
 */
function TransactionMark({ transaction, category }: { transaction: TransactionResponse; category: TransactionCategoryPresentation }) {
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
        icon: VestryIconName
        classicIcon: IconSvgElement
        kind: 'installment' | 'installment_fee' | 'installment_adjustment' | 'reconciliation' | 'transfer'
      }
    | undefined
  if (transaction.installment_kind === 'charge' || kind === 'installment_charge') {
    specialMark = {
      icon: 'fin_installment_steps',
      classicIcon: Calendar03Icon,
      kind: 'installment',
    }
  } else if (transaction.installment_kind === 'fee') {
    specialMark = {
      icon: 'bank_financial_fees',
      classicIcon: Coins01Icon,
      kind: 'installment_fee',
    }
  } else if (transaction.installment_kind === 'adjustment') {
    specialMark = {
      icon: 'fin_reconciliation_candidate_c1',
      classicIcon: BalanceScaleIcon,
      kind: 'installment_adjustment',
    }
  } else if (kind === 'reconciliation') {
    specialMark = {
      icon: 'fin_reconciliation_candidate_c1',
      classicIcon: BalanceScaleIcon,
      kind: 'reconciliation',
    }
  } else if (type === 'transfer' || kind === 'fx_exchange') {
    specialMark = {
      icon: 'fin_exchange',
      classicIcon: ArrowLeftRightIcon,
      kind: 'transfer',
    }
  }

  if (specialMark) {
    return (
      <span
        data-transaction-special-mark={specialMark.kind}
        className="flex size-6 shrink-0 items-center justify-center"
        role="img"
        aria-label={specialMark.kind.replaceAll('_', ' ')}
        title={specialMark.kind.replaceAll('_', ' ')}
      >
        <VestryIcon name={specialMark.icon} size={20} classicIcon={specialMark.classicIcon} classicSize={12} />
      </span>
    )
  }

  return (
    <span
      data-transaction-category-mark
      className="flex size-6 shrink-0 items-center justify-center"
      aria-hidden
    >
      <CategoryIconPreview iconKey={category.iconKey} name={category.name} color={category.color} size={20} />
    </span>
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
  category,
  accountsById,
  onEdit,
  layout = 'default',
  renderMetadata,
  subscriptionChargeCount,
  className,
}: TransactionCardProps) {
  const readOnly = isBalanceReconciliationTransaction(transaction)
  const canEdit = !readOnly && Boolean(onEdit)
  const categoryPresentation = resolveTransactionCategory(transaction, category)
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

  const meta = renderMetadata ?? ((_field: TransactionMetaField, content: ReactNode) => content)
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
    if (event.target !== event.currentTarget || !canEdit || (event.key !== 'Enter' && event.key !== ' ')) return
    event.preventDefault()
    onEdit?.(transaction)
  }

  return (
    <div
      role={canEdit ? 'button' : undefined}
      tabIndex={canEdit ? 0 : undefined}
      className={cn(
        'group flex items-center gap-3 py-3.5 transition-colors',
        layout === 'compact' && 'h-11 min-w-0 gap-1.5 py-0',
        canEdit ? 'cursor-pointer' : 'cursor-default',
        className
      )}
      onClick={handleOpenEdit}
      onKeyDown={handleOpenEditKeyDown}
    >
      <TransactionMark transaction={transaction} category={categoryPresentation} />

      {/* Transaction identity and metadata share one line. */}
      <div className="flex min-w-0 flex-1 items-center gap-3">
        <div
          className={cn(
            'min-w-0 max-w-[45%] shrink text-[13px] font-medium leading-snug',
            layout === 'compact' && 'max-w-none flex-1',
            installmentProgress || subscriptionId ? 'flex items-center gap-1.5' : 'truncate',
            readOnly ? 'text-muted-foreground' : 'text-foreground'
          )}
        >
          {installmentProgress ? (
            <>
              <span className="min-w-0 truncate">{transaction.description}</span>
              <span
                aria-label={`Installment progress: ${installmentProgress.current} of ${installmentProgress.total}`}
                className="inline-flex shrink-0 items-center gap-1 text-[11px] tabular-nums text-muted-foreground"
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
              {subscriptionChargeCount === undefined ? <SubscriptionYearChargeCount subscriptionId={subscriptionId} /> : <SubscriptionChargeCount count={subscriptionChargeCount} />}
            </>
          ) : (
            transaction.description || (readOnly ? 'Balance reconciliation' : '\u2014')
          )}
        </div>
        <div
          className={cn(
            'vestry-type-small flex min-w-0 flex-1 items-center gap-3 whitespace-nowrap text-subtle',
            layout === 'compact' && 'ml-auto max-w-[60%] flex-none gap-1.5'
          )}
          data-transaction-meta
        >
          {categoryPresentation.label ? meta('category', <TransactionCategoryPill category={categoryPresentation} />) : null}
          {readOnly || transaction.installment_kind === 'adjustment' ? (
            meta(systemEntryUsesDestination ? 'destination' : 'source', <TransactionAccountPill
              muted={layout === 'compact'}
              account={systemEntryUsesDestination ? destinationAccount : sourceAccount}
              accountId={systemEntryUsesDestination ? transaction.destination_account_id : transaction.source_account_id}
              fallback={systemEntryUsesDestination ? transaction.destination_account : transaction.source_account}
            />)
          ) : type === 'transfer' && (hasSourceAccount || hasDestinationAccount) ? (
            <span className="flex min-w-0 items-center gap-1.5">
              {meta('source', <TransactionAccountPill
              muted={layout === 'compact'}
                account={sourceAccount}
                accountId={transaction.source_account_id}
                fallback={transaction.source_account}
              />)}
              <VestryIcon name="fin_exchange" size={12} classicIcon={ArrowLeftRightIcon} className="shrink-0" />
              {hasDestinationAccount ? (
                meta('destination', <TransactionAccountPill
              muted={layout === 'compact'}
                  account={destinationAccount}
                  accountId={transaction.destination_account_id}
                  fallback={transaction.destination_account}
                />)
              ) : (
                <span className="truncate">{'\u2014'}</span>
              )}
            </span>
          ) : hasSourceAccount ? (
            meta('source', <TransactionAccountPill
              muted={layout === 'compact'}
              account={sourceAccount}
              accountId={transaction.source_account_id}
              fallback={transaction.source_account}
            />)
          ) : null}
          {visibleTags.length > 0 ? (
            <span className="flex min-w-0 items-center gap-1.5">
              {(layout === 'compact' ? visibleTags : visibleTags.slice(0, 3)).map((tag) => (
                <span key={tag} data-meta-kind="tag">{meta(`tag:${tag}`, <span title={tag} className={cn('inline-flex min-w-0 max-w-[7rem] items-center', layout === 'compact' && 'gap-1 rounded-full border border-border/70 px-2 py-0.5 text-[11px]')}>
                  {layout === 'compact' ? (
                    <HugeiconsIcon icon={HashtagIcon} size={12} strokeWidth={1.7} className="shrink-0" aria-hidden />
                  ) : '#'}
                  <span className="min-w-0 truncate">{tag}</span>
                </span>)}</span>
              ))}
              {layout !== 'compact' && visibleTags.length > 3 ? (
                <span className="shrink-0 tabular-nums">+{visibleTags.length - 3}</span>
              ) : null}
            </span>
          ) : null}
          {layout === 'compact' && shouldShowOriginalAmount ? (
            <span data-meta-kind="money">{meta('money', <span
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-border/70 px-2 py-0.5 text-[12px] leading-4 tabular-nums text-secondary-text"
              aria-label={`Original amount in ${originalCurrency}`}
              title={`Original amount in ${originalCurrency}`}
            >
              <CurrencyFlag code={originalCurrency} variant="small" appearance="picker" className="size-3" />
              <MoneyParts
                amount={originalAmount}
                currency={originalCurrency}
                options={TX_LIST_DECIMALS}
                sign={amountSign}
              />
            </span>)}</span>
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
                className="inline-flex size-6 items-center justify-center rounded-md text-subtle transition-colors hover:bg-muted hover:text-foreground"
                aria-label="Edit transaction"
                title="Edit transaction"
              >
                <VestryIcon name="pencil" size={16} />
              </button>
            ) : null}
            <DeleteTransactionButton transaction={transaction} />
          </div>
        ) : null}
        <div className={cn('flex items-center gap-2 whitespace-nowrap tabular-nums', layout === 'compact' && 'min-w-[84px] justify-end')}>
          <span
            className={cn(
              'text-[14px] font-normal tracking-tight',
              readOnly ? 'text-muted-foreground' : 'text-foreground',
              layout === 'compact' && 'text-[13px]'
            )}
          >
            <MoneyParts
              amount={reportingAmount}
              currency={reportingCurrency}
              options={TX_LIST_DECIMALS}
              sign={amountSign}
            />
          </span>
          {layout !== 'compact' && shouldShowOriginalAmount ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <span
                  tabIndex={0}
                  aria-label={`Original amount in ${originalCurrency}`}
                  className="inline-flex cursor-help items-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
                >
                  <CurrencyFlag code={originalCurrency} variant="small" appearance="picker" className="size-3" />
                </span>
              </TooltipTrigger>
              <TooltipContent
                side="top"
                className="flex items-center gap-1.5"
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

function DeleteTransactionButton({ transaction }: { transaction: TransactionResponse }) {
  const deleteTransaction = useDeleteTransaction()
  const handleDelete = async () => {
    if (!confirm('Delete this transaction?')) return

    try {
      await deleteTransaction.mutateAsync(transaction)
    } catch (error) {
      console.error('Failed to delete transaction:', error)
      toast.error(error instanceof Error ? error.message : 'Could not delete transaction.')
    }
  }

  return <button type="button" onClick={(event) => { event.stopPropagation(); void handleDelete() }}
    disabled={deleteTransaction.isPending}
    className="inline-flex size-6 items-center justify-center rounded-md text-subtle hover:bg-muted hover:text-rose-ink disabled:opacity-40"
    aria-label="Delete transaction" title="Delete transaction"><VestryIcon name="trash" size={16} /></button>
}
