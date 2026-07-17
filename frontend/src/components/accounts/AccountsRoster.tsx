import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { cn } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import {
  ArrowRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo } from 'react'
import { Link } from 'react-router-dom'

const ACCOUNT_TYPE_CONFIG = [
  { value: 'asset', label: 'Assets' },
  { value: 'liability', label: 'Liabilities' },
  { value: 'income', label: 'Income' },
  { value: 'expense', label: 'Expenses' },
] as const

type AccountTypeKey = (typeof ACCOUNT_TYPE_CONFIG)[number]['value']

function accountReportingBalance(account: AccountResponse): number {
  return typeof account.current_balance_reporting === 'number' &&
    Number.isFinite(account.current_balance_reporting)
    ? account.current_balance_reporting
    : account.current_balance
}

function accountBadgeLabel(account: AccountResponse): string {
  if (account.card_last4) return `•••• ${account.card_last4}`
  if (account.subtype === 'credit_card') return 'Credit card'
  if (account.subtype) return account.subtype.replaceAll('_', ' ')
  return account.currency_code
}

function AccountRosterListRow({
  account,
  reportingCurrency,
}: {
  account: AccountResponse
  reportingCurrency: string
}) {
  const mainBalance = accountReportingBalance(account)
  const originalCurrency = account.currency_code
  const showOriginalBalance = originalCurrency.toUpperCase() !== reportingCurrency.toUpperCase()

  return (
    <li>
      <Link
        to={`/accounts/${account.id}`}
        className="group grid min-h-14 grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-3 px-3.5 py-3 transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900 focus-visible:ring-inset"
        aria-label={`Open ${account.name}`}
      >
        <div className="min-w-0">
          <div className="truncate text-[13px] font-medium tracking-tight text-zinc-900">
            {account.name}
          </div>
          <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-[11px] text-zinc-400">
            <span className="truncate">{accountBadgeLabel(account)}</span>
            <span className="shrink-0 text-zinc-300">/</span>
            <span className="shrink-0 font-mono">{account.currency_code}</span>
          </div>
        </div>

        <div className="min-w-0 text-right">
          <div className="whitespace-nowrap text-[13px] font-medium tracking-tight text-zinc-900 tabular-nums">
            <MoneyParts
              amount={mainBalance}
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
        </div>

        <HugeiconsIcon
          icon={ArrowRight01Icon}
          size={14}
          strokeWidth={1.6}
          className="shrink-0 text-zinc-300 transition-[color,transform] group-hover:translate-x-0.5 group-hover:text-zinc-600"
          aria-hidden
        />
      </Link>
    </li>
  )
}

function GroupPanel({
  label,
  group,
  reportingCurrency,
  className,
}: {
  label: string
  group: AccountResponse[]
  reportingCurrency: string
  className?: string
}) {
  const subtotal = useMemo(() => {
    return group.reduce((sum, acc) => sum + accountReportingBalance(acc), 0)
  }, [group])

  return (
    <MetricCard
      label={
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="min-w-0 truncate font-normal text-zinc-700">{label}</span>
          <span className="shrink-0 tabular-nums text-muted-foreground/70">{group.length}</span>
        </span>
      }
      headerEnd={
        group.length > 0 ? (
          <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground">
            <MoneyParts
              amount={subtotal}
              currency={reportingCurrency}
              options={currencyMoneyOptions(reportingCurrency)}
            />
          </span>
        ) : null
      }
      className={cn('w-full', className)}
      contentClassName="p-0"
    >
      {group.length > 0 ? (
        <ul className="divide-y divide-zinc-100">
          {group.map((account) => (
            <AccountRosterListRow
              key={account.id}
              account={account}
              reportingCurrency={reportingCurrency}
            />
          ))}
        </ul>
      ) : (
        <div className="m-4 rounded-xl border border-dashed border-zinc-200 p-6 text-sm text-muted-foreground">
          No {label.toLowerCase()} configured.
        </div>
      )}
    </MetricCard>
  )
}

export interface AccountsRosterProps {
  accounts: AccountResponse[]
  reportingCurrency: string
}

export function AccountsRoster({ accounts, reportingCurrency }: AccountsRosterProps) {
  const grouped = useMemo(() => {
    const groups: Record<AccountTypeKey, AccountResponse[]> = {
      asset: [],
      liability: [],
      income: [],
      expense: [],
    }
    for (const account of accounts) {
      const key = account.type as AccountTypeKey
      if (groups[key]) groups[key].push(account)
    }
    for (const key of Object.keys(groups) as AccountTypeKey[]) {
      groups[key].sort((a, b) => a.name.localeCompare(b.name))
    }
    return groups
  }, [accounts])

  const mainPanels = ACCOUNT_TYPE_CONFIG.filter(
    ({ value }) => (value === 'asset' || value === 'liability') && grouped[value].length > 0
  )
  const secondaryPanels = ACCOUNT_TYPE_CONFIG.filter(
    ({ value }) => (value === 'income' || value === 'expense') && grouped[value].length > 0
  )

  if (mainPanels.length === 0 && secondaryPanels.length === 0) return null

  return (
    <section aria-label="Accounts roster" className="flex w-full min-w-0 flex-col gap-4">
      {mainPanels.length > 0 ? (
        <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-2">
          {mainPanels.map(({ value, label }) => (
            <GroupPanel
              key={value}
              label={label}
              group={grouped[value]}
              reportingCurrency={reportingCurrency}
            />
          ))}
        </div>
      ) : null}

      {secondaryPanels.length > 0 ? (
        <div className="grid-flow-dense grid grid-cols-1 gap-4 lg:grid-cols-2">
          {secondaryPanels.map(({ value, label }) => (
            <GroupPanel
              key={value}
              label={label}
              group={grouped[value]}
              reportingCurrency={reportingCurrency}
            />
          ))}
        </div>
      ) : null}
    </section>
  )
}
