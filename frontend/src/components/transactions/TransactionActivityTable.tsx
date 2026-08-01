import type { AccountAssignmentLedgerAccount } from '@/components/accounts/AccountAssignmentPicker'
import { VestryAccountPill } from '@/components/accounts/VestryAccountPill'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Skeleton } from '@/components/ui/skeleton'
import { CategorySelectionCheckbox } from '@/features/categories/CategorySelectionCheckbox'
import { cn } from '@/lib/utils'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { HugeiconsIcon } from '@hugeicons/react'
import { type MutableRefObject, useMemo } from 'react'
import { splitCategoryPath } from './categoryUi'
import { type TransactionResponse, isBalanceReconciliationTransaction } from './types'

export type TransactionActivityAmountBasis = 'transaction' | 'reporting'
export type TransactionActivityDensity = 'default' | 'compact'

const ACTIVITY_HEADER_CELL_CLASS =
  'sticky top-0 z-10 border-b border-zinc-100 bg-white px-2 text-xs text-left font-normal text-zinc-500'
const EMPTY_VALUE_MARK = '–'
const ACTIVITY_LOADING_ROW_IDS = [
  'activity-loading-1',
  'activity-loading-2',
  'activity-loading-3',
  'activity-loading-4',
  'activity-loading-5',
]

function formatActivityDate(value: string): string {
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
  return EMPTY_VALUE_MARK
}

function categoryLabel(transaction: TransactionResponse): string | null {
  const display =
    transaction.category_path ?? transaction.category_name ?? transaction.category ?? null
  if (!display) return null
  const meta = splitCategoryPath(display)
  if (!meta) return display
  return [meta.parent, meta.child].filter(Boolean).join(' · ') || null
}

function ActivityAccountPill({
  name,
  accountId,
  accountsById,
}: {
  name?: string | null
  accountId?: string | null
  accountsById: ReadonlyMap<string, AccountAssignmentLedgerAccount>
}) {
  const accountName = name?.trim()
  if (!accountName) return null
  const account = accountId ? accountsById.get(accountId) : undefined
  return (
    <VestryAccountPill
      value={accountName}
      accountName={accountName}
      cardLast4={account?.card_last4}
      network={account?.card_network}
      variant="account"
      size="sm"
    />
  )
}

function ActivityAccountCell({
  transaction,
  accountsById,
}: {
  transaction: TransactionResponse
  accountsById: ReadonlyMap<string, AccountAssignmentLedgerAccount>
}) {
  const source = transaction.source_account
  const destination = transaction.destination_account

  if (transaction.type === 'transfer') {
    const hasSource = Boolean(source?.trim())
    const hasDestination = Boolean(destination?.trim())
    if (!hasSource && !hasDestination) {
      return <span className="text-zinc-300">{EMPTY_VALUE_MARK}</span>
    }

    return (
      <span className="inline-flex min-w-0 max-w-full items-center gap-1">
        <ActivityAccountPill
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
        <ActivityAccountPill
          name={destination}
          accountId={transaction.destination_account_id}
          accountsById={accountsById}
        />
      </span>
    )
  }

  const primary = transaction.type === 'income' ? destination || source : source || destination
  const primaryId =
    transaction.type === 'income'
      ? transaction.destination_account_id
      : transaction.source_account_id

  return primary?.trim() ? (
    <ActivityAccountPill name={primary} accountId={primaryId} accountsById={accountsById} />
  ) : (
    <span className="text-zinc-300">{EMPTY_VALUE_MARK}</span>
  )
}

function ActivityAmountCell({
  transaction,
  amountBasis,
}: {
  transaction: TransactionResponse
  amountBasis: TransactionActivityAmountBasis
}) {
  const type = transaction.type as 'expense' | 'income' | 'transfer'
  const amountSign = type === 'expense' ? '−' : type === 'income' ? '+' : undefined
  const readOnly = isBalanceReconciliationTransaction(transaction)

  if (amountBasis === 'reporting') {
    const reportingAmount = Number.isFinite(transaction.amount_base)
      ? transaction.amount_base
      : transaction.amount
    const reportingCurrency = transaction.reporting_currency || transaction.currency
    return (
      <MoneyParts
        amount={reportingAmount}
        currency={reportingCurrency}
        sign={amountSign}
        options={currencyMoneyOptions(reportingCurrency)}
        className={readOnly ? 'text-zinc-500' : 'text-zinc-900'}
      />
    )
  }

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
      <div className="flex min-w-0 flex-col items-end whitespace-nowrap tabular-nums">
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
    <MoneyParts
      amount={transaction.amount}
      currency={transaction.currency}
      sign={amountSign}
      options={currencyMoneyOptions(transaction.currency)}
      className={readOnly ? 'text-zinc-500' : 'text-zinc-900'}
    />
  )
}

function ActivityTableHeader({
  selectionEnabled,
  allSelected,
  someSelected,
  visibleIds,
  showAccount,
  showCategory,
  headerSurface,
  density,
  onToggleSelectAll,
}: {
  selectionEnabled: boolean
  allSelected: boolean
  someSelected: boolean
  visibleIds: string[]
  showAccount: boolean
  showCategory: boolean
  headerSurface: boolean
  density: TransactionActivityDensity
  onToggleSelectAll?: (ids: string[]) => void
}) {
  const headerCellClassName = cn(
    ACTIVITY_HEADER_CELL_CLASS,
    density === 'compact' ? 'h-8' : 'h-9',
    headerSurface && 'border-b-0 bg-zinc-50 first:rounded-l-[10px] last:rounded-r-[10px]'
  )
  return (
    <thead>
      <tr>
        <th scope="col" className={cn(headerCellClassName, 'group/header pl-0')}>
          {selectionEnabled ? (
            <CategorySelectionCheckbox
              checked={allSelected ? true : someSelected ? 'indeterminate' : false}
              onCheckedChange={() => onToggleSelectAll?.(visibleIds)}
              label="Select all visible transactions"
              className={cn(
                'absolute -left-5 top-1/2 -translate-y-1/2 focus-visible:opacity-100',
                someSelected ? 'opacity-100' : 'opacity-0 group-hover/header:opacity-100'
              )}
            />
          ) : null}
          Date
        </th>
        <th scope="col" className={headerCellClassName}>
          Transaction
        </th>
        {showAccount ? (
          <th scope="col" className={headerCellClassName}>
            Account
          </th>
        ) : null}
        {showCategory ? (
          <th scope="col" className={headerCellClassName}>
            Category
          </th>
        ) : null}
        <th scope="col" className={cn(headerCellClassName, 'pr-0 text-right')}>
          Amount
        </th>
      </tr>
    </thead>
  )
}

function ActivityLoadingRows({
  showAccount,
  showCategory,
  headerSurface,
  density,
}: {
  showAccount: boolean
  showCategory: boolean
  headerSurface: boolean
  density: TransactionActivityDensity
}) {
  return (
    <tbody aria-label="Loading recent activity">
      {ACTIVITY_LOADING_ROW_IDS.map((rowId) => (
        <tr key={rowId} className={density === 'compact' ? 'h-9' : 'h-11'}>
          <td className="px-2 pl-0">
            <Skeleton className="h-3 w-10 rounded-sm bg-zinc-100" />
          </td>
          <td className="px-2">
            <Skeleton className="h-3 w-36 rounded-sm bg-zinc-100" />
          </td>
          {showAccount ? (
            <td className="px-2">
              <Skeleton className="h-5 w-24 rounded-full bg-zinc-100" />
            </td>
          ) : null}
          {showCategory ? (
            <td className="px-2">
              <Skeleton className="h-3 w-24 rounded-sm bg-zinc-100" />
            </td>
          ) : null}
          <td className="px-2 pr-0">
            <Skeleton className="ml-auto h-3 w-20 rounded-sm bg-zinc-100" />
          </td>
        </tr>
      ))}
    </tbody>
  )
}

export function TransactionActivityTable({
  transactions,
  accounts = null,
  amountBasis = 'transaction',
  loading = false,
  activeTransactionId = null,
  selectedIds = new Set<string>(),
  onActivate,
  onToggleSelect,
  onToggleSelectAll,
  buttonRefs,
  horizontalScroll = false,
  edgeBleed = false,
  showAccount = true,
  showCategory = true,
  headerSurface = false,
  density = 'default',
  className,
}: {
  transactions: TransactionResponse[]
  accounts?: AccountAssignmentLedgerAccount[] | null
  amountBasis?: TransactionActivityAmountBasis
  loading?: boolean
  activeTransactionId?: string | null
  selectedIds?: ReadonlySet<string>
  onActivate?: (transaction: TransactionResponse) => void
  onToggleSelect?: (transactionId: string) => void
  onToggleSelectAll?: (ids: string[]) => void
  buttonRefs?: MutableRefObject<Map<string, HTMLButtonElement>>
  horizontalScroll?: boolean
  /** Extend row states into the owning list gutter without changing column alignment. */
  edgeBleed?: boolean
  showAccount?: boolean
  showCategory?: boolean
  headerSurface?: boolean
  density?: TransactionActivityDensity
  className?: string
}) {
  const compact = density === 'compact'
  const rowHeightClass = compact ? 'h-9' : 'h-11'
  const cellPadClass = compact ? 'py-1' : 'py-2'
  const accountsById = useMemo(() => {
    const map = new Map<string, AccountAssignmentLedgerAccount>()
    for (const account of accounts ?? []) map.set(account.id, account)
    return map
  }, [accounts])
  const visibleIds = useMemo(
    () => transactions.map((transaction) => transaction.id),
    [transactions]
  )
  const selectionEnabled = Boolean(onToggleSelect && onToggleSelectAll)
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

  return (
    <div
      className={cn(
        'w-full min-w-0',
        horizontalScroll ? 'overflow-x-auto scrollbar-hide' : 'overflow-visible',
        className
      )}
    >
      <table
        aria-label="Transaction activity"
        className={cn(
          'w-full table-fixed border-separate border-spacing-0 bg-white text-[13px]',
          showAccount || showCategory ? 'min-w-[760px]' : null
        )}
        data-transaction-activity-table
      >
        {showAccount || showCategory ? (
          <colgroup>
            <col className="w-[72px]" />
            <col className="w-[30%]" />
            {showAccount ? <col className="w-[24%]" /> : null}
            {showCategory ? <col className="w-[22%]" /> : null}
            <col className="w-[18%]" />
          </colgroup>
        ) : (
          <colgroup>
            <col className="w-[18%]" />
            <col className="w-[44%]" />
            <col className="w-[38%]" />
          </colgroup>
        )}
        <ActivityTableHeader
          selectionEnabled={selectionEnabled}
          allSelected={allSelected}
          someSelected={someSelected}
          visibleIds={visibleIds}
          showAccount={showAccount}
          showCategory={showCategory}
          headerSurface={headerSurface}
          density={density}
          onToggleSelectAll={onToggleSelectAll}
        />
        {loading ? (
          <ActivityLoadingRows
            showAccount={showAccount}
            showCategory={showCategory}
            headerSurface={headerSurface}
            density={density}
          />
        ) : (
          <tbody>
            {transactions.map((transaction) => {
              const readOnly = isBalanceReconciliationTransaction(transaction)
              const canActivate = Boolean(onActivate) && !readOnly
              const selected = selectedIds.has(transaction.id)
              const selectedAbove = selectedAdjacency.get(transaction.id)?.above ?? false
              const selectedBelow = selectedAdjacency.get(transaction.id)?.below ?? false
              const title = transactionTitle(transaction)
              const category = categoryLabel(transaction)

              return (
                <tr
                  key={transaction.id}
                  data-transaction-activity-row
                  data-active={transaction.id === activeTransactionId ? 'true' : undefined}
                  data-selected={selected ? 'true' : undefined}
                  onClick={(event) => {
                    if (!canActivate) return
                    const target = event.target as HTMLElement
                    if (target.closest('button, input, [role="checkbox"]')) return
                    onActivate?.(transaction)
                  }}
                  onKeyDown={(event) => {
                    if (!canActivate || (event.key !== 'Enter' && event.key !== ' ')) return
                    const target = event.target as HTMLElement
                    if (target.closest('button, input, [role="checkbox"]')) return
                    event.preventDefault()
                    onActivate?.(transaction)
                  }}
                  tabIndex={canActivate ? 0 : undefined}
                  className={cn(
                    'group [&>td]:transition-colors',
                    rowHeightClass,
                    edgeBleed &&
                      '[&>td:first-child]:relative [&>td:first-child]:before:pointer-events-none [&>td:first-child]:before:absolute [&>td:first-child]:before:inset-y-0 [&>td:first-child]:before:right-full [&>td:first-child]:before:w-8 [&>td:first-child]:before:transition-colors [&>td:last-child]:relative [&>td:last-child]:after:pointer-events-none [&>td:last-child]:after:absolute [&>td:last-child]:after:inset-y-0 [&>td:last-child]:after:left-full [&>td:last-child]:after:w-6 [&>td:last-child]:after:transition-colors',
                    canActivate &&
                      cn(
                        'cursor-pointer hover:[&>td]:bg-zinc-100/80',
                        edgeBleed &&
                          'hover:[&>td:first-child]:before:rounded-l-[10px] hover:[&>td:first-child]:before:bg-zinc-100/80 hover:[&>td:last-child]:after:rounded-r-[10px] hover:[&>td:last-child]:after:bg-zinc-100/80'
                      ),
                    transaction.id === activeTransactionId &&
                      cn(
                        '[&>td]:bg-zinc-100',
                        edgeBleed &&
                          '[&>td:first-child]:before:rounded-l-[10px] [&>td:first-child]:before:bg-zinc-100 [&>td:last-child]:after:rounded-r-[10px] [&>td:last-child]:after:bg-zinc-100'
                      ),
                    selected &&
                      cn(
                        '[&>td]:bg-zinc-100 group-hover:[&>td]:bg-zinc-100',
                        edgeBleed &&
                          '[&>td:first-child]:before:bg-zinc-100 [&>td:last-child]:after:bg-zinc-100'
                      ),
                    selected &&
                      !selectedAbove &&
                      (edgeBleed
                        ? '[&>td:first-child]:before:rounded-tl-[10px] [&>td:last-child]:after:rounded-tr-[10px]'
                        : '[&>td:first-child]:rounded-tl-[10px] [&>td:last-child]:rounded-tr-[10px]'),
                    selected &&
                      !selectedBelow &&
                      (edgeBleed
                        ? '[&>td:first-child]:before:rounded-bl-[10px] [&>td:last-child]:after:rounded-br-[10px]'
                        : '[&>td:first-child]:rounded-bl-[10px] [&>td:last-child]:rounded-br-[10px]')
                  )}
                >
                  <td
                    className={cn('relative px-2 pl-0 tabular-nums text-zinc-600', cellPadClass)}
                  >
                    {selectionEnabled ? (
                      <CategorySelectionCheckbox
                        checked={selected}
                        onCheckedChange={() => onToggleSelect?.(transaction.id)}
                        label={`Select transaction: ${title}`}
                        className={cn(
                          'absolute -left-5 top-1/2 z-[1] -translate-y-1/2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100',
                          selected && 'opacity-100'
                        )}
                      />
                    ) : null}
                    {formatActivityDate(transaction.date)}
                  </td>
                  <td className={cn('min-w-0 px-2', cellPadClass)}>
                    {canActivate ? (
                      <button
                        ref={(node) => {
                          if (!buttonRefs) return
                          if (node) buttonRefs.current.set(transaction.id, node)
                          else buttonRefs.current.delete(transaction.id)
                        }}
                        type="button"
                        aria-current={transaction.id === activeTransactionId ? 'true' : undefined}
                        aria-label={`Review transaction: ${title}`}
                        onClick={(event) => {
                          event.stopPropagation()
                          onActivate?.(transaction)
                        }}
                        className={cn(
                          '-ml-1.5 box-border block h-6 max-w-full rounded-md bg-transparent px-1.5 text-left text-[13px] font-medium leading-5 outline-none transition-[background-color,box-shadow] duration-150 ease-out',
                          readOnly ? 'text-zinc-500' : 'text-zinc-900',
                          'hover:bg-white hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.06)] focus:bg-white focus:shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_0_0_3px_rgba(0,0,0,0.05)]'
                        )}
                      >
                        <span className="block truncate">{title}</span>
                      </button>
                    ) : (
                      <span
                        className={cn(
                          'block truncate',
                          readOnly ? 'text-zinc-500' : 'text-zinc-900'
                        )}
                      >
                        {title}
                      </span>
                    )}
                  </td>
                  {showAccount ? (
                    <td className={cn('min-w-0 px-2', cellPadClass)}>
                      <ActivityAccountCell transaction={transaction} accountsById={accountsById} />
                    </td>
                  ) : null}
                  {showCategory ? (
                    <td className={cn('min-w-0 truncate px-2 text-zinc-900', cellPadClass)}>
                      {category ?? <span className="text-zinc-300">{EMPTY_VALUE_MARK}</span>}
                    </td>
                  ) : null}
                  <td
                    className={cn('min-w-0 px-2 pr-0 text-right tabular-nums', cellPadClass)}
                  >
                    <ActivityAmountCell transaction={transaction} amountBasis={amountBasis} />
                  </td>
                </tr>
              )
            })}
          </tbody>
        )}
      </table>
    </div>
  )
}
