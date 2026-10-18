import type { AccountAssignmentLedgerAccount } from '@/components/accounts/AccountAssignmentPicker'
import { TransactionAccountPill, TransactionCategoryPill } from './TransactionMetadataPills'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Skeleton } from '@/components/ui/skeleton'
import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { CategorySelectionCheckbox } from '@/features/categories/CategorySelectionCheckbox'
import { cn } from '@/lib/utils'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { HugeiconsIcon } from '@hugeicons/react'
import { type MutableRefObject, useMemo } from 'react'
import type { CategoryRecord } from '@/features/categories/types'
import { type TransactionResponse, isBalanceReconciliationTransaction } from './types'

export type TransactionActivityAmountBasis = 'transaction' | 'reporting'
export type TransactionActivityDensity = 'default' | 'compact'

const ACTIVITY_HEADER_CELL_CLASS =
  'border-b border-border-soft bg-background px-2 text-xs text-left font-normal text-muted-foreground'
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

function ActivityAccountPill({
  name,
  accountId,
  accountsById,
}: {
  name?: string | null
  accountId?: string | null
  accountsById: ReadonlyMap<string, AccountAssignmentLedgerAccount>
}) {
  return (
    <TransactionAccountPill
      account={accountId ? accountsById.get(accountId) : undefined}
      accountId={accountId}
      fallback={name}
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
      return <span className="text-disabled">{EMPTY_VALUE_MARK}</span>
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
            className="shrink-0 text-subtle"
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
    <span className="text-disabled">{EMPTY_VALUE_MARK}</span>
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
        className={readOnly ? 'text-muted-foreground' : 'text-foreground'}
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
        <span className={cn('text-[13px]', readOnly ? 'text-muted-foreground' : 'text-foreground')}>
          Sent{' '}
          <MoneyParts
            amount={transaction.original_amount}
            currency={transaction.original_currency}
            options={currencyMoneyOptions(transaction.original_currency)}
          />
        </span>
        <span className="text-[11px] text-muted-foreground">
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
      className={readOnly ? 'text-muted-foreground' : 'text-foreground'}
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
  dataTable,
  showBalance,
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
  dataTable: boolean
  showBalance: boolean
  density: TransactionActivityDensity
  onToggleSelectAll?: (ids: string[]) => void
}) {
  const headerCellClassName = cn(
    ACTIVITY_HEADER_CELL_CLASS,
    density === 'compact' ? 'h-8' : 'h-9',
    headerSurface && 'border-b-0 bg-surface-soft first:rounded-l-[10px] last:rounded-r-[10px]'
  )
  return (
    <TableHeader className="bg-background [&_tr]:border-b-0">
      <TableRow className="hover:bg-transparent">
        {dataTable && selectionEnabled ? (
          <TableHead scope="col" className={headerCellClassName}>
            <CategorySelectionCheckbox
              checked={allSelected ? true : someSelected ? 'indeterminate' : false}
              onCheckedChange={() => onToggleSelectAll?.(visibleIds)}
              label="Select all visible transactions"
            />
          </TableHead>
        ) : null}
        <TableHead scope="col" className={cn(headerCellClassName, 'group/header pl-0')}>
          {selectionEnabled && !dataTable ? (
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
        </TableHead>
        <TableHead scope="col" className={headerCellClassName}>
          Transaction
        </TableHead>
        {showAccount ? (
          <TableHead scope="col" className={headerCellClassName}>
            Account
          </TableHead>
        ) : null}
        {showCategory ? (
          <TableHead scope="col" className={headerCellClassName}>
            Category
          </TableHead>
        ) : null}
        <TableHead scope="col" className={cn(headerCellClassName, 'pr-0 text-right')}>
          Amount
        </TableHead>
        {showBalance ? (
          <TableHead scope="col" className={cn(headerCellClassName, 'text-right')}>
            Balance after
          </TableHead>
        ) : null}
      </TableRow>
    </TableHeader>
  )
}

function ActivityLoadingRows({
  selectionColumn = false,
  showBalance = false,
  showAccount,
  showCategory,
  density,
}: {
  selectionColumn?: boolean
  showBalance?: boolean
  showAccount: boolean
  showCategory: boolean
  density: TransactionActivityDensity
}) {
  return (
    <TableBody aria-label="Loading recent activity">
      {ACTIVITY_LOADING_ROW_IDS.map((rowId) => (
        <TableRow
          key={rowId}
          className={cn(
            'border-border-soft hover:bg-transparent',
            density === 'compact' ? 'h-9' : 'h-11'
          )}
        >
          {selectionColumn ? <TableCell /> : null}
          <TableCell className="px-2 pl-0">
            <Skeleton className="h-3 w-10 rounded-sm bg-muted" />
          </TableCell>
          <TableCell className="px-2">
            <Skeleton className="h-3 w-36 rounded-sm bg-muted" />
          </TableCell>
          {showAccount ? (
            <TableCell className="px-2">
              <Skeleton className="h-5 w-24 rounded-full bg-muted" />
            </TableCell>
          ) : null}
          {showCategory ? (
            <TableCell className="px-2">
              <Skeleton className="h-3 w-24 rounded-sm bg-muted" />
            </TableCell>
          ) : null}
          <TableCell className="px-2 pr-0">
            <Skeleton className="ml-auto h-3 w-20 rounded-sm bg-muted" />
          </TableCell>
          {showBalance ? (
            <TableCell>
              <Skeleton className="ml-auto h-3 w-20 rounded-sm bg-muted" />
            </TableCell>
          ) : null}
        </TableRow>
      ))}
    </TableBody>
  )
}

export function TransactionActivityTable({
  transactions,
  accounts = null,
  categories = null,
  amountBasis = 'transaction',
  loading = false,
  activeTransactionId = null,
  selectedIds = new Set<string>(),
  onActivate,
  onToggleSelect,
  onToggleSelectAll,
  buttonRefs,
  edgeBleed = false,
  showAccount = true,
  showCategory = true,
  headerSurface = false,
  density = 'default',
  appearance = 'activity',
  showBalance = false,
  emptyMessage = 'No transactions found.',
  className,
}: {
  transactions: TransactionResponse[]
  accounts?: AccountAssignmentLedgerAccount[] | null
  categories?: readonly Pick<CategoryRecord, 'id' | 'color' | 'icon_key'>[] | null
  amountBasis?: TransactionActivityAmountBasis
  loading?: boolean
  activeTransactionId?: string | null
  selectedIds?: ReadonlySet<string>
  onActivate?: (transaction: TransactionResponse) => void
  onToggleSelect?: (transactionId: string) => void
  onToggleSelectAll?: (ids: string[]) => void
  buttonRefs?: MutableRefObject<Map<string, HTMLButtonElement>>
  /** Extend row states into the owning list gutter without changing column alignment. */
  edgeBleed?: boolean
  showAccount?: boolean
  showCategory?: boolean
  headerSurface?: boolean
  density?: TransactionActivityDensity
  appearance?: 'activity' | 'data-table'
  showBalance?: boolean
  emptyMessage?: string
  className?: string
}) {
  const categoryIcons = useMemo(
    () => new Map((categories ?? []).map((category) => [category.id, category.icon_key])),
    [categories]
  )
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

  const dataTable = appearance === 'data-table'
  const TableComponent = dataTable ? VestryDataTable : 'table'

  return (
    <TableComponent
      aria-label="Transaction activity"
      className={cn(
        'w-full table-fixed border-separate border-spacing-0 bg-background text-[13px]',
        showAccount || showCategory ? 'min-w-[760px]' : null,
        appearance === 'data-table' &&
          'vestry-answer-table min-w-[1100px] [&_th]:relative [&_th]:border-0 [&_th]:bg-transparent [&_th]:px-4 [&_th]:py-2.5 [&_td]:px-4 [&_td]:py-2.5',
        dataTable && '[&_td:first-child]:whitespace-nowrap [&_th]:whitespace-nowrap',
        className
      )}
      data-transaction-activity-table
    >
      {dataTable ? (
        <colgroup>
          {selectionEnabled ? <col className="w-10" /> : null}
          <col className="w-[100px]" />
          <col />
          {showAccount ? <col className="w-[200px]" /> : null}
          {showCategory ? <col className="w-[150px]" /> : null}
          <col className="w-[160px]" />
          {showBalance ? <col className="w-[180px]" /> : null}
        </colgroup>
      ) : showAccount || showCategory ? (
        <colgroup>
          <col className={appearance === 'data-table' ? 'w-[112px]' : 'w-[72px]'} />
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
        dataTable={dataTable}
        showBalance={showBalance}
        density={density}
        onToggleSelectAll={onToggleSelectAll}
      />
      {loading ? (
        <ActivityLoadingRows
          selectionColumn={dataTable && selectionEnabled}
          showBalance={showBalance}
          showAccount={showAccount}
          showCategory={showCategory}
          density={density}
        />
      ) : (
        <TableBody>
          {transactions.length === 0 ? (
            <TableRow>
              <TableCell
                colSpan={
                  3 +
                  Number(showAccount) +
                  Number(showCategory) +
                  Number(showBalance) +
                  Number(dataTable && selectionEnabled)
                }
                className="h-28 text-center text-muted-foreground"
              >
                {emptyMessage}
              </TableCell>
            </TableRow>
          ) : null}
          {transactions.map((transaction) => {
            const readOnly = isBalanceReconciliationTransaction(transaction)
            const canActivate = Boolean(onActivate)
            const selected = selectedIds.has(transaction.id)
            const selectedAbove = selectedAdjacency.get(transaction.id)?.above ?? false
            const selectedBelow = selectedAdjacency.get(transaction.id)?.below ?? false
            const title = transactionTitle(transaction)
            const category =
              transaction.category_path ?? transaction.category_name ?? transaction.category

            return (
              <TableRow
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
                  'group border-border-soft hover:bg-transparent [&>td]:transition-colors',
                  rowHeightClass,
                  edgeBleed &&
                    '[&>td:first-child]:relative [&>td:first-child]:before:pointer-events-none [&>td:first-child]:before:absolute [&>td:first-child]:before:inset-y-0 [&>td:first-child]:before:right-full [&>td:first-child]:before:w-8 [&>td:first-child]:before:transition-colors [&>td:last-child]:relative [&>td:last-child]:after:pointer-events-none [&>td:last-child]:after:absolute [&>td:last-child]:after:inset-y-0 [&>td:last-child]:after:left-full [&>td:last-child]:after:w-6 [&>td:last-child]:after:transition-colors',
                  canActivate &&
                    cn(
                      'cursor-pointer hover:[&>td]:bg-muted/80',
                      edgeBleed &&
                        'hover:[&>td:first-child]:before:rounded-l-[10px] hover:[&>td:first-child]:before:bg-muted/80 hover:[&>td:last-child]:after:rounded-r-[10px] hover:[&>td:last-child]:after:bg-muted/80'
                    ),
                  transaction.id === activeTransactionId &&
                    cn(
                      '[&>td]:bg-muted',
                      edgeBleed &&
                        '[&>td:first-child]:before:rounded-l-[10px] [&>td:first-child]:before:bg-muted [&>td:last-child]:after:rounded-r-[10px] [&>td:last-child]:after:bg-muted'
                    ),
                  selected &&
                    cn(
                      '[&>td]:bg-muted group-hover:[&>td]:bg-muted',
                      edgeBleed &&
                        '[&>td:first-child]:before:bg-muted [&>td:last-child]:after:bg-muted'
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
                {dataTable && selectionEnabled ? (
                  <TableCell>
                    <CategorySelectionCheckbox
                      checked={selected}
                      onCheckedChange={() => onToggleSelect?.(transaction.id)}
                      label={`Select transaction: ${title}`}
                      className={cn(
                        'opacity-0 group-hover:opacity-100 focus-visible:opacity-100',
                        selected && 'opacity-100'
                      )}
                    />
                  </TableCell>
                ) : null}
                <TableCell
                  className={cn(
                    'relative whitespace-nowrap px-2 pl-0 tabular-nums text-secondary-text',
                    cellPadClass
                  )}
                >
                  {selectionEnabled && !dataTable ? (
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
                </TableCell>
                <TableCell className={cn('min-w-0 px-2', cellPadClass)}>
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
                        readOnly ? 'text-muted-foreground' : 'text-foreground',
                        'hover:bg-background hover:shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.08),0_1px_2px_-1px_rgba(0,0,0,calc(0.06*var(--shadow-strength)))] focus:bg-background focus:shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.12),0_0_0_3px_rgb(var(--surface-edge-rgb)/0.05)]'
                      )}
                    >
                      <span className="block truncate">{title}</span>
                    </button>
                  ) : (
                    <span
                      className={cn(
                        'block truncate',
                        readOnly ? 'text-muted-foreground' : 'text-foreground'
                      )}
                    >
                      {title}
                    </span>
                  )}
                </TableCell>
                {showAccount ? (
                  <TableCell className={cn('min-w-0 px-2', cellPadClass)}>
                    <ActivityAccountCell transaction={transaction} accountsById={accountsById} />
                  </TableCell>
                ) : null}
                {showCategory ? (
                  <TableCell className={cn('min-w-0 truncate px-2 text-foreground', cellPadClass)}>
                    {category ? (
                      <TransactionCategoryPill
                        display={category}
                        iconKey={
                          transaction.category_icon_key ?? (transaction.category_id
                            ? categoryIcons.get(transaction.category_id)
                            : undefined)
                        }
                      />
                    ) : (
                      <span className="text-disabled">{EMPTY_VALUE_MARK}</span>
                    )}
                  </TableCell>
                ) : null}
                <TableCell
                  className={cn(
                    'min-w-0 whitespace-nowrap px-2 pr-0 text-right tabular-nums',
                    cellPadClass
                  )}
                >
                  <ActivityAmountCell transaction={transaction} amountBasis={amountBasis} />
                </TableCell>
                {showBalance ? (
                  <TableCell className="whitespace-nowrap text-right tabular-nums">
                    {transaction.account_balance_after != null &&
                    transaction.account_balance_currency ? (
                      <MoneyParts
                        amount={transaction.account_balance_after}
                        currency={transaction.account_balance_currency}
                        options={currencyMoneyOptions(transaction.account_balance_currency)}
                      />
                    ) : (
                      <span className="text-muted-foreground">–</span>
                    )}
                  </TableCell>
                ) : null}
              </TableRow>
            )
          })}
        </TableBody>
      )}
    </TableComponent>
  )
}
