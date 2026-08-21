import { TableSectionHeaderRow } from '@/components/accounts/TableSectionHeaderRow'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowDown02Icon, ArrowUp02Icon } from '@/components/common/sharpArrowIcons'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import type { AccountResponse } from '@/shared/api'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { HugeiconsIcon } from '@hugeicons/react'
import { formatDistanceToNowStrict, parseISO } from 'date-fns'
import { useMemo, useState } from 'react'
import { Link } from 'react-router'

const ACCOUNT_TYPE_CONFIG = [
  { value: 'asset', label: 'Assets' },
  { value: 'liability', label: 'Liabilities' },
  { value: 'credit_card', label: 'Credit cards' },
  { value: 'income', label: 'Income' },
  { value: 'expense', label: 'Expenses' },
] as const

type AccountTypeKey = (typeof ACCOUNT_TYPE_CONFIG)[number]['value']
type AccountSortColumn = 'account' | 'lastActivity' | 'currency' | 'balance' | 'limit'
type SortDirection = 'asc' | 'desc'

interface AccountSort {
  column: AccountSortColumn
  direction: SortDirection
}

function accountReportingBalance(account: AccountResponse): number {
  return typeof account.current_balance_reporting === 'number' &&
    Number.isFinite(account.current_balance_reporting)
    ? account.current_balance_reporting
    : account.current_balance
}

function lastActivityTimestamp(account: AccountResponse): number | null {
  if (!account.last_activity_date) return null
  const timestamp = parseISO(account.last_activity_date).getTime()
  return Number.isFinite(timestamp) ? timestamp : null
}

function creditLimit(account: AccountResponse): number | null {
  const value = account.type === 'credit_card' ? account.credit_card?.credit_limit : null
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function compareNullableNumbers(
  a: number | null,
  b: number | null,
  direction: SortDirection
): number {
  if (a == null) return b == null ? 0 : 1
  if (b == null) return -1
  return (a - b) * (direction === 'asc' ? 1 : -1)
}

function compareAccounts(a: AccountResponse, b: AccountResponse, sort: AccountSort): number {
  let comparison: number
  switch (sort.column) {
    case 'account':
      comparison = a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' })
      break
    case 'lastActivity':
      comparison = compareNullableNumbers(
        lastActivityTimestamp(a),
        lastActivityTimestamp(b),
        sort.direction
      )
      return comparison || a.name.localeCompare(b.name)
    case 'currency':
      comparison = a.currency_code.localeCompare(b.currency_code)
      break
    case 'balance':
      comparison = accountReportingBalance(a) - accountReportingBalance(b)
      break
    case 'limit':
      comparison = compareNullableNumbers(creditLimit(a), creditLimit(b), sort.direction)
      return comparison || a.name.localeCompare(b.name)
  }

  if (comparison !== 0) return sort.direction === 'asc' ? comparison : -comparison
  return a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' })
}

function SortableAccountHead({
  column,
  label,
  sort,
  onSort,
  align = 'left',
  className,
}: {
  column: AccountSortColumn
  label: string
  sort: AccountSort
  onSort: (column: AccountSortColumn) => void
  align?: 'left' | 'right'
  className: string
}) {
  const active = sort.column === column
  const ariaSort = active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : undefined

  return (
    <TableHead aria-sort={ariaSort} className={className}>
      <button
        type="button"
        aria-label={`Sort by ${label}`}
        onClick={() => onSort(column)}
        className={`flex h-full w-full items-center gap-1 rounded-sm transition-colors hover:text-zinc-700 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-zinc-400 ${
          align === 'right' ? 'justify-end text-right' : 'justify-start text-left'
        }`}
      >
        <span>{label}</span>
        {active ? (
          <HugeiconsIcon
            icon={sort.direction === 'asc' ? ArrowUp02Icon : ArrowDown02Icon}
            size={11}
            strokeWidth={1.8}
            aria-hidden
          />
        ) : null}
      </button>
    </TableHead>
  )
}

function formatLastActivity(value: AccountResponse['last_activity_date']): string {
  if (!value) return 'No activity'
  const date = parseISO(value)
  if (Number.isNaN(date.getTime())) return 'No activity'
  return formatDistanceToNowStrict(date, { addSuffix: true })
}

function CreditLimitDisplay({ account }: { account: AccountResponse }) {
  if (account.type !== 'credit_card') {
    return <span className="text-[12px] text-zinc-300">—</span>
  }

  const creditLimit = account.credit_card?.credit_limit
  if (typeof creditLimit !== 'number' || !Number.isFinite(creditLimit)) {
    return <span className="text-[12px] text-zinc-400">No limit</span>
  }

  const reportedExposure = account.credit_card?.total_exposure_amount
  const exposure =
    typeof reportedExposure === 'number' && Number.isFinite(reportedExposure)
      ? Math.max(reportedExposure, 0)
      : Math.max(-account.current_balance, 0)

  return (
    <span className="inline-flex items-baseline justify-end gap-1 whitespace-nowrap text-[12px] tabular-nums text-zinc-900">
      <MoneyParts
        amount={exposure}
        currency={account.currency_code}
        options={currencyMoneyOptions(account.currency_code)}
        currencyClassName="text-zinc-400"
      />
      <span className="text-zinc-300">/</span>
      <MoneyParts
        amount={creditLimit}
        currency={account.currency_code}
        options={currencyMoneyOptions(account.currency_code)}
        currencyClassName="text-zinc-400"
      />
    </span>
  )
}

function AccountRosterTableRow({
  account,
  reportingCurrency,
}: {
  account: AccountResponse
  reportingCurrency: string
}) {
  const reportingBalance = accountReportingBalance(account)
  const originalCurrency = account.currency_code
  const showOriginalBalance = originalCurrency.toUpperCase() !== reportingCurrency.toUpperCase()

  return (
    <TableRow className="relative border-0 hover:bg-zinc-50/70">
      <TableCell className="w-[32%] min-w-0 py-2 pl-4 pr-3 align-middle">
        <Link
          to={`/accounts/${account.id}`}
          className="block min-w-0 focus-visible:outline-none after:absolute after:inset-0 after:z-10 after:rounded-sm focus-visible:after:ring-1 focus-visible:after:ring-inset focus-visible:after:ring-zinc-400"
          aria-label={`Open ${account.name}`}
        >
          <span className="block truncate text-[13px] font-normal tracking-tight text-zinc-900">
            {account.name}
          </span>
        </Link>
      </TableCell>

      <TableCell className="w-[20%] whitespace-nowrap py-2 pl-3 pr-3 align-middle text-sm tabular-nums text-zinc-500">
        {formatLastActivity(account.last_activity_date)}
      </TableCell>

      <TableCell className="w-[12%] py-2 pl-3 pr-3 align-middle">
        <span className="inline-flex items-center gap-1.5">
          <CurrencyFlag code={originalCurrency} variant="small" />
          <span className="text-[11px] text-zinc-500">{originalCurrency}</span>
        </span>
      </TableCell>

      <TableCell className="w-[18%] py-2 pl-3 pr-3 text-right align-middle">
        <div className="whitespace-nowrap text-[13px] font-medium tracking-tight text-zinc-900 tabular-nums">
          <MoneyParts
            amount={reportingBalance}
            currency={reportingCurrency}
            options={currencyMoneyOptions(reportingCurrency)}
            currencyClassName="text-zinc-400"
          />
        </div>
        {showOriginalBalance ? (
          <div className="mt-0.5 whitespace-nowrap text-[10px] text-zinc-400 tabular-nums">
            <MoneyParts
              amount={account.current_balance}
              currency={originalCurrency}
              options={currencyMoneyOptions(originalCurrency)}
            />
          </div>
        ) : null}
      </TableCell>

      <TableCell className="w-[18%] py-2 pl-3 pr-4 text-right align-middle">
        <CreditLimitDisplay account={account} />
      </TableCell>
    </TableRow>
  )
}

function AccountGroupRows({
  label,
  group,
  reportingCurrency,
  showSpacer,
}: {
  label: string
  group: AccountResponse[]
  reportingCurrency: string
  showSpacer: boolean
}) {
  const [expanded, setExpanded] = useState(true)
  const subtotal = useMemo(
    () => group.reduce((sum, account) => sum + accountReportingBalance(account), 0),
    [group]
  )

  return (
    <>
      {showSpacer ? (
        <TableRow aria-hidden className="border-0 hover:bg-transparent">
          <TableCell colSpan={5} className="h-3 p-0" />
        </TableRow>
      ) : null}
      <TableSectionHeaderRow
        label={
          <span className="inline-flex items-baseline gap-1.5">
            <span>{label}</span>
            <span className="text-[11px] tabular-nums text-zinc-400">{group.length}</span>
          </span>
        }
        ariaLabel={`${label} accounts`}
        expanded={expanded}
        hasChildren={group.length > 0}
        onToggle={() => setExpanded((value) => !value)}
        trailingCells={[
          { key: 'last-activity' },
          { key: 'currency' },
          {
            key: 'balance',
            content: (
              <MoneyParts
                amount={subtotal}
                currency={reportingCurrency}
                options={currencyMoneyOptions(reportingCurrency)}
              />
            ),
            className: 'text-[11px] text-zinc-500',
          },
          { key: 'limit', className: 'pr-4' },
        ]}
      />
      {expanded
        ? group.map((account) => (
            <AccountRosterTableRow
              key={account.id}
              account={account}
              reportingCurrency={reportingCurrency}
            />
          ))
        : null}
    </>
  )
}

export interface AccountsRosterProps {
  accounts: AccountResponse[]
  reportingCurrency: string
}

export function AccountsRoster({ accounts, reportingCurrency }: AccountsRosterProps) {
  const [sort, setSort] = useState<AccountSort>({ column: 'account', direction: 'asc' })
  const groups = useMemo(() => {
    const grouped: Record<AccountTypeKey, AccountResponse[]> = {
      asset: [],
      liability: [],
      credit_card: [],
      income: [],
      expense: [],
    }
    for (const account of accounts) {
      const key = account.type as AccountTypeKey
      if (grouped[key]) grouped[key].push(account)
    }
    for (const key of Object.keys(grouped) as AccountTypeKey[]) {
      grouped[key].sort((a, b) => compareAccounts(a, b, sort))
    }
    return grouped
  }, [accounts, sort])

  const handleSort = (column: AccountSortColumn) => {
    setSort((current) =>
      current.column === column
        ? { column, direction: current.direction === 'asc' ? 'desc' : 'asc' }
        : { column, direction: 'asc' }
    )
  }

  const visibleGroups = ACCOUNT_TYPE_CONFIG.filter(({ value }) => groups[value].length > 0)
  if (visibleGroups.length === 0) return null

  return (
    <section aria-label="Accounts roster" className="w-full min-w-0">
      <Table aria-label="Accounts table" className="min-w-[920px] table-fixed">
        <TableHeader className="[&_tr]:border-b-0">
          <TableRow className="border-zinc-100 hover:bg-transparent">
            <SortableAccountHead
              column="account"
              label="Account"
              sort={sort}
              onSort={handleSort}
              className="h-10 w-[32%] pl-4 text-[11px] font-normal text-zinc-400"
            />
            <SortableAccountHead
              column="lastActivity"
              label="Last activity"
              sort={sort}
              onSort={handleSort}
              className="h-10 w-[20%] text-[11px] font-normal text-zinc-400"
            />
            <SortableAccountHead
              column="currency"
              label="Currency"
              sort={sort}
              onSort={handleSort}
              className="h-10 w-[12%] text-[11px] font-normal text-zinc-400"
            />
            <SortableAccountHead
              column="balance"
              label="Balance"
              sort={sort}
              onSort={handleSort}
              align="right"
              className="h-10 w-[18%] text-right text-[11px] font-normal text-zinc-400"
            />
            <SortableAccountHead
              column="limit"
              label="Limit"
              sort={sort}
              onSort={handleSort}
              align="right"
              className="h-10 w-[18%] pr-4 text-right text-[11px] font-normal text-zinc-400"
            />
          </TableRow>
        </TableHeader>
        <TableBody>
          {visibleGroups.map(({ value, label }, index) => (
            <AccountGroupRows
              key={value}
              label={label}
              group={groups[value]}
              reportingCurrency={reportingCurrency}
              showSpacer={index > 0}
            />
          ))}
        </TableBody>
      </Table>
    </section>
  )
}
