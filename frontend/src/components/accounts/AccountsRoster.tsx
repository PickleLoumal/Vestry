import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountValueDash } from '@/components/accounts/AccountValueDash'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { ArrowUp02Icon } from '@/components/common/sharpArrowIcons'
import { HoldingsPieIcon } from '@/components/ui/HoldingsPieIcon'
import { HoldingsTable } from '@/components/ui/holdings-table'
import type { AccountResponse } from '@/shared/api'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { HugeiconsIcon } from '@hugeicons/react'
import { parseISO } from 'date-fns'
import { useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'

const ACCOUNT_TYPE_CONFIG = [
  { value: 'asset', label: 'Assets' },
  { value: 'liability', label: 'Liabilities' },
  { value: 'credit_card', label: 'Credit cards' },
  { value: 'income', label: 'Income' },
  { value: 'expense', label: 'Expenses' },
] as const

type AccountSortColumn =
  | 'account'
  | 'type'
  | 'lastActivity'
  | 'currency'
  | 'balance'
  | 'utilization'
  | 'todayChange'
  | 'allTimeChange'
type SortDirection = 'asc' | 'desc'

interface AccountSort {
  column: AccountSortColumn
  direction: SortDirection
}

// Original nine-column grid with Quantity removed; keep the other source widths.
const ACCOUNT_COLUMNS = [
  { key: 'account', label: 'Account name', width: 256, align: 'left' },
  { key: 'type', label: 'Account', width: 136, align: 'left' },
  { key: 'currency', label: 'Currency', width: 111, align: 'right' },
  { key: 'utilization', label: 'Utilization', width: 147, align: 'right' },
  { key: 'lastActivity', label: 'Last activity', width: 115, align: 'right' },
  { key: 'todayChange', label: "Today's change", width: 141, align: 'right' },
  { key: 'balance', label: 'Balance', width: 124, align: 'right' },
  { key: 'allTimeChange', label: 'All-time change', width: 164, align: 'right' },
] as const
const ACCOUNT_TABLE_WIDTH = ACCOUNT_COLUMNS.reduce((total, column) => total + column.width, 0)

function AccountAmount({
  amount,
  currency,
  signed = false,
}: { amount: number; currency: string; signed?: boolean }) {
  return (
    <MoneyParts
      amount={amount}
      currency={currency}
      options={currencyMoneyOptions(currency)}
      sign={signed && amount > 0 ? '+' : ''}
    />
  )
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

function utilization(account: AccountResponse): number | null {
  return account.type === 'credit_card' ? (account.credit_card?.utilization_pct ?? null) : null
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
    case 'type':
      comparison = a.type.localeCompare(b.type)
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
      comparison = a.current_balance - b.current_balance
      break
    case 'utilization':
      return compareNullableNumbers(utilization(a), utilization(b), sort.direction)
    case 'todayChange':
      return compareNullableNumbers(
        a.balance_changes?.today_amount ?? null,
        b.balance_changes?.today_amount ?? null,
        sort.direction
      )
    case 'allTimeChange':
      return compareNullableNumbers(
        a.balance_changes?.all_time_amount ?? null,
        b.balance_changes?.all_time_amount ?? null,
        sort.direction
      )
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
}: {
  column: AccountSortColumn
  label: string
  sort: AccountSort | null
  onSort: (column: AccountSortColumn) => void
  align?: 'left' | 'right'
}) {
  const active = sort?.column === column
  const ariaSort = active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none'

  return (
    <th scope="col" aria-sort={ariaSort} data-align={align}>
      <button
        type="button"
        aria-label={`Sort by ${label}`}
        onClick={() => onSort(column)}
        className="vestry-holdings-sort"
      >
        <span>{label}</span>
        {active || (!sort && column === 'account') ? (
          <HugeiconsIcon
            icon={ArrowUp02Icon}
            className={active && sort.direction === 'desc' ? 'is-descending' : undefined}
            size={14}
            strokeWidth={2}
            aria-hidden
          />
        ) : null}
      </button>
    </th>
  )
}

function formatLastActivity(value: AccountResponse['last_activity_date']): string | null {
  if (!value) return null
  const date = parseISO(value)
  if (Number.isNaN(date.getTime())) return null
  return value.slice(0, 10)
}

function UtilizationDisplay({ account }: { account: AccountResponse }) {
  const percent = utilization(account)
  if (percent == null) return <AccountValueDash />
  return (
    <span className="vestry-holdings-allocation">
      {percent.toFixed(2)}%
      <HoldingsPieIcon percent={percent} className="vestry-holdings-allocation-icon" />
    </span>
  )
}

function BalanceChange({
  account,
  period,
}: { account: AccountResponse; period: 'today' | 'all_time' }) {
  const changes = account.balance_changes
  const amount = changes?.[`${period}_amount`]
  const percent = changes?.[`${period}_percent`]
  if (amount == null || !changes) return <AccountValueDash title="Balance change unavailable" />
  const tone = amount < 0 ? 'negative' : amount > 0 ? 'positive' : 'neutral'
  return (
    <span
      className="vestry-holdings-return"
      data-tone={tone}
      title={
        period === 'today'
          ? `Balance change on ${changes.as_of}`
          : `Balance change since ${changes.since ?? 'the recorded opening balance'}`
      }
    >
      <AccountAmount amount={amount} currency={changes.currency} signed />
      {percent != null ? (
        <span className="vestry-holdings-return-tag" aria-label={`${percent.toFixed(2)}%`}>
          {Math.abs(percent).toFixed(2)}%
        </span>
      ) : null}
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
  const navigate = useNavigate()
  const rowRef = useRef<HTMLTableRowElement>(null)
  const openDetails = () => {
    const rect = rowRef.current?.querySelector('[data-card-thumbnail]')?.getBoundingClientRect()
    navigate(`/accounts/${account.id}`, {
      state: rect ? {
        accountCardOrigin: {
          accountId: account.id,
          left: rect.left,
          top: rect.top,
          width: rect.width,
          height: rect.height,
        },
      } : undefined,
    })
  }
  const reportingBalance = accountReportingBalance(account)
  const originalCurrency = account.currency_code

  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: The native account Link owns keyboard activation; this only extends its mouse hit area to the row.
    <tr
      ref={rowRef}
      className="vestry-holdings-row cursor-pointer"
      onClick={(event) => {
        if (!(event.target as Element).closest('a')) openDetails()
      }}
    >
      <td data-align="left">
        <Link
          to={`/accounts/${account.id}`}
          className="vestry-holdings-security"
          style={{ columnGap: 'calc(var(--holdings-unit) * 12)' }}
          aria-label={`Open ${account.name}`}
          onClick={(event) => {
            if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
            event.preventDefault()
            openDetails()
          }}
        >
          <AccountCardThumbnail account={account} />
          <span className="vestry-holdings-security-name" title={account.name}>
            {account.name}
          </span>
        </Link>
      </td>

      <td className="vestry-holdings-account-cell">
        <code className="vestry-holdings-account">
          {ACCOUNT_TYPE_CONFIG.find(({ value }) => value === account.type)?.label ?? account.type}
        </code>
      </td>

      <td>{originalCurrency}</td>

      <td>
        <UtilizationDisplay account={account} />
      </td>

      <td className="vestry-holdings-muted">
        {formatLastActivity(account.last_activity_date) ?? <AccountValueDash />}
      </td>

      <td>
        <BalanceChange account={account} period="today" />
      </td>

      <td
        title={moneyDisplayString(
          reportingBalance,
          reportingCurrency,
          currencyMoneyOptions(reportingCurrency)
        )}
      >
        <div className="vestry-holdings-total">
          <AccountAmount amount={account.current_balance} currency={originalCurrency} />
        </div>
      </td>

      <td>
        <BalanceChange account={account} period="all_time" />
      </td>
    </tr>
  )
}

export interface AccountsRosterProps {
  accounts: AccountResponse[]
  reportingCurrency: string
}

export function AccountsRoster({ accounts, reportingCurrency }: AccountsRosterProps) {
  const [sort, setSort] = useState<AccountSort | null>(null)
  const ordered = useMemo(() => {
    return sort ? [...accounts].sort((a, b) => compareAccounts(a, b, sort)) : accounts
  }, [accounts, sort])

  const handleSort = (column: AccountSortColumn) => {
    setSort((current) =>
      current?.column === column
        ? current.direction === 'asc'
          ? { column, direction: 'desc' }
          : null
        : { column, direction: 'asc' }
    )
  }

  return (
    <section aria-label="Accounts roster" className="w-full min-w-0">
      <HoldingsTable label="Accounts table">
        <colgroup>
          {ACCOUNT_COLUMNS.map(({ key, width }) => (
            <col key={key} style={{ width: `${(width / ACCOUNT_TABLE_WIDTH) * 100}%` }} />
          ))}
        </colgroup>
        <thead>
          <tr>
            {ACCOUNT_COLUMNS.map(({ key, label, align }) => (
              <SortableAccountHead
                key={key}
                column={key}
                label={label}
                sort={sort}
                onSort={handleSort}
                align={align}
              />
            ))}
          </tr>
        </thead>
        <tbody>
          {ordered.map((account) => (
            <AccountRosterTableRow
              key={account.id}
              account={account}
              reportingCurrency={reportingCurrency}
            />
          ))}
          {ordered.length === 0 ? (
            <tr>
              <td colSpan={ACCOUNT_COLUMNS.length} className="vestry-holdings-empty">
                No accounts to display.
              </td>
            </tr>
          ) : null}
        </tbody>
      </HoldingsTable>
      <output className="sr-only" aria-live="polite">
        {sort
          ? `Sorted by ${ACCOUNT_COLUMNS.find(({ key }) => key === sort.column)?.label}, ${sort.direction === 'asc' ? 'ascending' : 'descending'}.`
          : 'Original account order.'}
      </output>
    </section>
  )
}
