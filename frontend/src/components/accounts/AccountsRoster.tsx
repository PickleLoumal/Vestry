import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { resolveCardNetwork } from '@/components/accounts/CreditCardVisual'
import { Card, CardContent } from '@/components/ui/Card'
import { cn, formatCurrency } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CardStackIcon,
  ChevronRightIcon,
  LayersIcon,
} from '@radix-ui/react-icons'
import { useMemo } from 'react'
import { Link } from 'react-router-dom'

const ACCOUNT_TYPE_CONFIG = [
  { value: 'asset', label: 'Assets', icon: LayersIcon },
  { value: 'liability', label: 'Liabilities', icon: CardStackIcon },
  { value: 'income', label: 'Income', icon: ArrowDownIcon },
  { value: 'expense', label: 'Expenses', icon: ArrowUpIcon },
] as const

type AccountTypeKey = (typeof ACCOUNT_TYPE_CONFIG)[number]['value']

function formatMoney(amount: number, currencyCode: string): string {
  return formatCurrency(amount, currencyCode, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

/* ────────────────────────── group panel ────────────────────────── */

function accountReportingBalance(account: AccountResponse): number {
  return typeof account.current_balance_reporting === 'number' &&
    Number.isFinite(account.current_balance_reporting)
    ? account.current_balance_reporting
    : account.current_balance
}

function AccountRow({
  account,
  reportingCurrency,
}: {
  account: AccountResponse
  reportingCurrency: string
}) {
  const network = resolveCardNetwork(account.card_network, account.name)
  const isVisa = network === 'visa'
  const isMC = network === 'mastercard'
  const isCreditCard = account.subtype === 'credit_card'
  const creditLimit = account.credit_card?.credit_limit
  const utilizationPct = account.credit_card?.utilization_pct
  const mainBalance = accountReportingBalance(account)
  const originalCurrency = account.currency_code
  const showOriginalBalance = originalCurrency.toUpperCase() !== reportingCurrency.toUpperCase()

  return (
    <Link
      to={`/accounts/${account.id}`}
      className="group flex items-center justify-between gap-4 rounded-md px-3 py-3 transition-colors hover:bg-zinc-50"
    >
      <div className="flex min-w-0 items-center gap-3">
        <div className="flex size-10 shrink-0 items-center justify-center rounded-full border border-zinc-200/60 bg-zinc-100/80">
          {isVisa ? (
            <img src={visaLogoUrl} alt="Visa" className="w-6 opacity-90" />
          ) : isMC ? (
            <img src={mastercardSymbolUrl} alt="Mastercard" className="w-6 opacity-90" />
          ) : (
            <span className="text-[10px] font-medium uppercase tracking-wide text-zinc-400">
              {account.currency_code.slice(0, 3)}
            </span>
          )}
        </div>
        <div className="flex min-w-0 flex-col">
          <span className="truncate text-sm font-medium text-zinc-900">{account.name}</span>
          <div className="flex items-center gap-1.5 text-[11px] text-zinc-500">
            <span>{account.currency_code}</span>
            {account.subtype ? (
              <>
                <span className="text-zinc-300">·</span>
                <span className="truncate">{account.subtype.replaceAll('_', ' ')}</span>
              </>
            ) : null}
            {isCreditCard && typeof creditLimit === 'number' ? (
              <>
                <span className="text-zinc-300">·</span>
                <span className="truncate">
                  Limit {formatMoney(creditLimit, account.currency_code)}
                </span>
              </>
            ) : null}
            {isCreditCard && typeof utilizationPct === 'number' ? (
              <>
                <span className="text-zinc-300">·</span>
                <span>{utilizationPct.toFixed(0)}% used</span>
              </>
            ) : null}
            {!account.include_net_worth ? (
              <>
                <span className="text-zinc-300">·</span>
                <span>Excluded</span>
              </>
            ) : null}
          </div>
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-3">
        <div className="flex flex-col items-end">
          <span className="text-sm font-medium tabular-nums text-zinc-900">
            {formatMoney(mainBalance, reportingCurrency)}
          </span>
          {showOriginalBalance ? (
            <span className="text-[11px] tabular-nums text-zinc-400">
              {formatMoney(account.current_balance, originalCurrency)}
            </span>
          ) : null}
        </div>
        <ChevronRightIcon
          className="size-4 text-zinc-300 transition-colors group-hover:text-zinc-500"
          aria-hidden
        />
      </div>
    </Link>
  )
}

function GroupPanel({
  type,
  label,
  Icon,
  group,
  reportingCurrency,
}: {
  type: AccountTypeKey
  label: string
  Icon: (typeof ACCOUNT_TYPE_CONFIG)[number]['icon']
  group: AccountResponse[]
  reportingCurrency: string
}) {
  const subtotal = useMemo(() => {
    return group.reduce((sum, acc) => sum + accountReportingBalance(acc), 0)
  }, [group, reportingCurrency])

  return (
    <Card className="border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none">
      <div className="flex h-[29px] w-full items-center justify-between gap-2 px-1">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Icon className="size-3.5 text-zinc-400" aria-hidden />
          <span className="font-medium text-zinc-700">{label}</span>
          <span className="tabular-nums text-muted-foreground/70">{group.length}</span>
        </div>
        {group.length > 0 ? (
          <span className="text-[11px] tabular-nums text-muted-foreground">
            {formatMoney(subtotal, reportingCurrency)}
          </span>
        ) : null}
      </div>
      <Card className="border-zinc-200/80 bg-white shadow-sm">
        <CardContent
          className={cn(
            'flex flex-col gap-0.5 p-2',
            type === 'income' || type === 'expense' ? 'sm:p-2' : 'sm:p-2'
          )}
        >
          {group.map((account) => (
            <AccountRow key={account.id} account={account} reportingCurrency={reportingCurrency} />
          ))}
        </CardContent>
      </Card>
    </Card>
  )
}

/* ────────────────────────── public roster ────────────────────────── */

export interface AccountsRosterProps {
  accounts: AccountResponse[]
  reportingCurrency: string
}

/**
 * Bottom roster — renders the four account-type panels as a responsive
 * two-column grid (stacking on narrow viewports). Mirrors the "Pricing
 * calculation / Taxable job calculation" two-card row in the reference.
 */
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

  const visiblePanels = ACCOUNT_TYPE_CONFIG.filter(({ value }) => grouped[value].length > 0)

  if (visiblePanels.length === 0) return null

  return (
    <section
      aria-label="Accounts roster"
      className="grid grid-cols-1 gap-4 lg:grid-cols-2 lg:gap-6"
    >
      {visiblePanels.map(({ value, label, icon }) => (
        <GroupPanel
          key={value}
          type={value}
          label={label}
          Icon={icon}
          group={grouped[value]}
          reportingCurrency={reportingCurrency}
        />
      ))}
    </section>
  )
}
