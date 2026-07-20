import type { AccountAssignmentLedgerAccount } from '@/components/accounts/AccountAssignmentPicker'
import { AccountFilledIdentityPill } from '@/components/accounts/AccountFilledIdentityPill'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { CategorySelectionCheckbox } from '@/features/categories/CategorySelectionCheckbox'
import { cn } from '@/lib/utils'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { CheckmarkCircle02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type MutableRefObject, useMemo } from 'react'
import { splitCategoryPath } from './categoryUi'
import type { TransactionResponse } from './types'
import { isBalanceReconciliationTransaction } from './types'

/** Visual cousin of `CSV_IMPORT_REVIEW_QUEUE_GRID` for posted ledger rows. */
export const ACCOUNT_TRANSACTION_QUEUE_GRID =
  'grid-cols-[72px_minmax(200px,1.2fr)_minmax(140px,1fr)_minmax(120px,0.9fr)_minmax(110px,0.85fr)]'

function formatQueueDate(value: string): string {
  const [year, month, day] = value.split('-').map(Number)
  if (!year || !month || !day) return value
  return new Date(year, month - 1, day).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
  })
}

function transactionTitle(transaction: TransactionResponse): string {
  const description = transaction.description?.trim()
  if (description) return description
  if (isBalanceReconciliationTransaction(transaction)) return 'Balance reconciliation'
  return '—'
}

function categoryLabel(transaction: TransactionResponse): string | null {
  const display =
    transaction.category_path ?? transaction.category_name ?? transaction.category ?? null
  if (!display) return null
  const meta = splitCategoryPath(display)
  if (!meta) return display
  return [meta.parent, meta.child].filter(Boolean).join(' · ') || null
}

function QueueAccountPill({
  name,
  accountId,
  accountsById,
}: {
  name?: string | null
  accountId?: string | null
  accountsById?: Map<string, AccountAssignmentLedgerAccount>
}) {
  const accountName = name?.trim()
  if (!accountName) return null
  const account = accountId ? accountsById?.get(accountId) : undefined
  return (
    <AccountFilledIdentityPill
      account={account ?? null}
      name={accountName}
      className="[&_span.min-w-0]:max-w-[7rem]"
    />
  )
}

function QueueAccountCell({
  transaction,
  accountsById,
}: {
  transaction: TransactionResponse
  accountsById?: Map<string, AccountAssignmentLedgerAccount>
}) {
  const isTransfer = transaction.type === 'transfer'
  const source = transaction.source_account
  const destination = transaction.destination_account
  if (isTransfer) {
    const hasSource = Boolean(source?.trim())
    const hasDestination = Boolean(destination?.trim())
    if (!hasSource && !hasDestination) {
      return <span className="text-zinc-300">—</span>
    }
    return (
      <span className="inline-flex min-w-0 max-w-full items-center gap-1">
        <QueueAccountPill
          name={source}
          accountId={transaction.source_account_id}
          accountsById={accountsById}
        />
        {hasSource && hasDestination ? (
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={10}
            strokeWidth={1.8}
            className="shrink-0 text-zinc-400"
            aria-hidden
          />
        ) : null}
        <QueueAccountPill
          name={destination}
          accountId={transaction.destination_account_id}
          accountsById={accountsById}
        />
      </span>
    )
  }
  const primary =
    transaction.type === 'income' ? destination || source : source || destination
  const primaryId =
    transaction.type === 'income'
      ? transaction.destination_account_id
      : transaction.source_account_id
  return primary?.trim() ? (
    <QueueAccountPill name={primary} accountId={primaryId} accountsById={accountsById} />
  ) : (
    <span className="text-zinc-300">—</span>
  )
}

function QueueAmountCell({ transaction }: { transaction: TransactionResponse }) {
  const type = transaction.type as 'expense' | 'income' | 'transfer'
  const amountSign = type === 'expense' ? '−' : type === 'income' ? '+' : undefined
  const readOnly = isBalanceReconciliationTransaction(transaction)

  const isCrossCurrencyTransfer =
    type === 'transfer' &&
    transaction.original_amount != null &&
    transaction.original_currency != null &&
    transaction.settled_amount != null &&
    transaction.settled_currency != null &&
    transaction.original_currency.toUpperCase() !== transaction.settled_currency.toUpperCase()

  if (
    isCrossCurrencyTransfer &&
    transaction.original_amount != null &&
    transaction.original_currency &&
    transaction.settled_amount != null &&
    transaction.settled_currency
  ) {
    return (
      <div className="flex min-w-0 flex-col items-start whitespace-nowrap tabular-nums">
        <span className={cn('text-[13px]', readOnly ? 'text-zinc-500' : 'text-zinc-900')}>
          Sent{' '}
          <MoneyParts
            amount={transaction.original_amount}
            currency={transaction.original_currency}
            options={currencyMoneyOptions(transaction.original_currency)}
          />
        </span>
        <span className="text-[11px] text-zinc-500">
          Received{' '}
          <MoneyParts
            amount={transaction.settled_amount}
            currency={transaction.settled_currency}
            options={currencyMoneyOptions(transaction.settled_currency)}
          />
        </span>
      </div>
    )
  }

  return (
    <span className={cn('truncate whitespace-nowrap', readOnly ? 'text-zinc-500' : 'text-zinc-900')}>
      <MoneyParts
        amount={transaction.amount}
        currency={transaction.currency}
        sign={amountSign}
        options={currencyMoneyOptions(transaction.currency)}
        className={readOnly ? 'text-zinc-500' : 'text-zinc-900'}
      />
    </span>
  )
}

function QueueRow({
  transaction,
  active,
  selected,
  selectedAbove,
  selectedBelow,
  disabled,
  accountsById,
  onActivate,
  onToggleSelect,
  buttonRefs,
}: {
  transaction: TransactionResponse
  active: boolean
  selected: boolean
  selectedAbove: boolean
  selectedBelow: boolean
  disabled: boolean
  accountsById?: Map<string, AccountAssignmentLedgerAccount>
  onActivate: (transaction: TransactionResponse) => void
  onToggleSelect: (transactionId: string) => void
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const readOnly = isBalanceReconciliationTransaction(transaction)
  const canActivate = !disabled && !readOnly
  const title = transactionTitle(transaction)
  const category = categoryLabel(transaction)

  return (
    <div
      role="row"
      data-account-transaction-queue-row
      data-active={active ? 'true' : undefined}
      data-selected={selected ? 'true' : undefined}
      onClick={(event) => {
        if (!canActivate) return
        const target = event.target as HTMLElement
        if (target.closest('button, input, [role="checkbox"]')) return
        onActivate(transaction)
      }}
      className={cn(
        'group relative isolate grid h-11 items-center gap-2 rounded-[10px] py-2 text-[13px]',
        ACCOUNT_TRANSACTION_QUEUE_GRID,
        canActivate ? 'cursor-pointer' : 'cursor-default'
      )}
    >
      <span
        aria-hidden
        data-account-transaction-queue-row-background
        className={cn(
          'pointer-events-auto absolute inset-y-0 -left-8 -right-6 z-0 transition-colors',
          selected
            ? [
                'bg-zinc-100 group-hover:bg-zinc-100',
                selectedAbove ? 'rounded-t-none' : 'rounded-t-[10px]',
                selectedBelow ? 'rounded-b-none' : 'rounded-b-[10px]',
              ]
            : active
              ? 'rounded-[10px] bg-zinc-100'
              : canActivate
                ? 'rounded-[10px] group-hover:bg-zinc-100/80'
                : 'rounded-[10px]'
        )}
      />
      <div role="cell" className="relative z-[1] tabular-nums text-zinc-600">
        <CategorySelectionCheckbox
          checked={selected}
          onCheckedChange={() => onToggleSelect(transaction.id)}
          label={`Select transaction: ${title}`}
          className={cn(
            'absolute -left-5 top-1/2 z-[3] -translate-y-1/2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100',
            selected && 'opacity-100'
          )}
        />
        {formatQueueDate(transaction.date)}
      </div>
      <div role="cell" className="relative z-[1] min-w-0">
        <button
          ref={(node) => {
            if (node) buttonRefs.current.set(transaction.id, node)
            else buttonRefs.current.delete(transaction.id)
          }}
          type="button"
          disabled={!canActivate}
          aria-current={active ? 'true' : undefined}
          aria-label={`Review transaction: ${title}`}
          onClick={(event) => {
            event.stopPropagation()
            if (canActivate) onActivate(transaction)
          }}
          className={cn(
            'relative z-[2] -ml-1.5 box-border block h-6 max-w-full rounded-md bg-transparent px-1.5 text-left text-[13px] font-medium leading-5 outline-none transition-[background-color,box-shadow] duration-150 ease-out',
            readOnly ? 'text-zinc-500' : 'text-zinc-900',
            canActivate &&
              'hover:bg-white hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.06)] focus:bg-white focus:shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_0_0_3px_rgba(0,0,0,0.05)]'
          )}
        >
          <span className="block truncate">{title}</span>
        </button>
      </div>
      <div role="cell" className="relative z-[1] min-w-0">
        <QueueAccountCell transaction={transaction} accountsById={accountsById} />
      </div>
      <div role="cell" className="relative z-[1] min-w-0 truncate text-zinc-900">
        {category ?? <span className="text-zinc-300">—</span>}
      </div>
      <div role="cell" className="relative z-[1] min-w-0">
        <QueueAmountCell transaction={transaction} />
      </div>
    </div>
  )
}

export function AccountTransactionQueue({
  transactions,
  activeTransactionId,
  selectedIds,
  accounts = null,
  loading = false,
  emptyLabel = 'No transactions found for this account.',
  onActivate,
  onToggleSelect,
  onToggleSelectAll,
  buttonRefs,
  className,
}: {
  transactions: TransactionResponse[]
  activeTransactionId: string | null
  selectedIds: Set<string>
  /** Ledger accounts for network logo + last4 on identity pills. */
  accounts?: AccountAssignmentLedgerAccount[] | null
  loading?: boolean
  emptyLabel?: string
  onActivate: (transaction: TransactionResponse) => void
  onToggleSelect: (transactionId: string) => void
  onToggleSelectAll: (ids: string[]) => void
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
  className?: string
}) {
  const items = useMemo(() => transactions, [transactions])
  const accountsById = useMemo(() => {
    const map = new Map<string, AccountAssignmentLedgerAccount>()
    for (const account of accounts ?? []) map.set(account.id, account)
    return map
  }, [accounts])
  const visibleIds = useMemo(() => items.map((tx) => tx.id), [items])
  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedIds.has(id))
  const someSelected = visibleIds.some((id) => selectedIds.has(id))
  const selectedAdjacency = useMemo(() => {
    const adjacency = new Map<string, { above: boolean; below: boolean }>()
    visibleIds.forEach((id, index) => {
      if (!selectedIds.has(id)) return
      adjacency.set(id, {
        above: index > 0 && selectedIds.has(visibleIds[index - 1]),
        below: index < visibleIds.length - 1 && selectedIds.has(visibleIds[index + 1]),
      })
    })
    return adjacency
  }, [selectedIds, visibleIds])

  if (loading) {
    return (
      <div className="flex min-h-64 flex-col items-center justify-center px-6 text-center text-sm text-zinc-500">
        Loading transactions…
      </div>
    )
  }

  if (items.length === 0) {
    return (
      <div className="flex min-h-64 flex-col items-center justify-center px-6 text-center">
        <HugeiconsIcon
          icon={CheckmarkCircle02Icon}
          size={22}
          strokeWidth={1.5}
          className="text-zinc-400"
          aria-hidden
        />
        <p className="mt-3 text-sm font-medium text-zinc-800">{emptyLabel}</p>
      </div>
    )
  }

  return (
    <div className={cn('h-full w-full min-w-0 overflow-visible pt-1', className)}>
      <div
        role="table"
        aria-label="Account transactions"
        className="w-full min-w-[960px] overflow-visible bg-white"
        data-account-transaction-queue
      >
        <div
          role="row"
          className={cn(
            'sticky top-0 z-10 grid items-center gap-2 bg-white py-3 text-[11px] font-normal text-zinc-500',
            ACCOUNT_TRANSACTION_QUEUE_GRID
          )}
        >
          <div role="columnheader" className="group/header relative">
            <CategorySelectionCheckbox
              checked={allSelected ? true : someSelected ? 'indeterminate' : false}
              onCheckedChange={() => onToggleSelectAll(visibleIds)}
              label="Select all visible transactions"
              className={cn(
                'absolute -left-5 top-1/2 -translate-y-1/2 focus-visible:opacity-100',
                someSelected ? 'opacity-100' : 'opacity-0 group-hover/header:opacity-100'
              )}
            />
            Date
          </div>
          <div role="columnheader">Transaction</div>
          <div role="columnheader">Account</div>
          <div role="columnheader">Category</div>
          <div role="columnheader">Amount</div>
        </div>
        <div role="rowgroup">
          {items.map((transaction) => (
            <QueueRow
              key={transaction.id}
              transaction={transaction}
              active={transaction.id === activeTransactionId}
              selected={selectedIds.has(transaction.id)}
              selectedAbove={selectedAdjacency.get(transaction.id)?.above ?? false}
              selectedBelow={selectedAdjacency.get(transaction.id)?.below ?? false}
              disabled={false}
              accountsById={accountsById}
              onActivate={onActivate}
              onToggleSelect={onToggleSelect}
              buttonRefs={buttonRefs}
            />
          ))}
        </div>
      </div>
    </div>
  )
}
