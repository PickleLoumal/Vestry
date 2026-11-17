import { CompactMoney } from '@/components/common/CompactMoney'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import type { AccountResponse } from '@/shared/api'
import { Invoice02Icon, Layers01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQuery } from '@tanstack/react-query'
import { InlineCardNetworkLogo } from './InlineCardNetworkLogo'
import { ACCOUNT_KIND_OPTIONS, CARD_NETWORK_OPTIONS } from './accountClassification'
import { accountStatementsQueryOptions, currentAccountStatement } from './accountStatementsQuery'
import { StatementPaymentProgress, statementPaymentProgress } from './StatementPaymentProgress'

function CurrentStatementPayment({ account, loadData }: { account: AccountResponse; loadData: boolean }) {
  const query = useQuery({
    ...accountStatementsQueryOptions(account.id),
    enabled: loadData && Boolean(account.credit_card?.current_statement_date),
    retry: false,
    refetchOnWindowFocus: false,
  })
  const statement = currentAccountStatement(account, query.data ?? [])
  if (!account.credit_card?.current_statement_date) return null
  if (query.isPending)
    return (
      <output className="text-[11px] text-[var(--session-hover-description)]">
        Loading payment status…
      </output>
    )
  if (query.isError)
    return (
      <p className="text-[11px] text-[var(--session-hover-description)]">
        Could not load payment status.{' '}
        <button
          type="button"
          className="underline underline-offset-2"
          onClick={() => void query.refetch()}
        >
          Retry
        </button>
      </p>
    )
  if (!statement)
    return (
      <p className="text-[11px] text-[var(--session-hover-description)]">No current statement.</p>
    )
  const payment = statementPaymentProgress(
    statement.spending_progress?.cumulative_payments ?? [],
    statement.statement_balance
  )
  return (
    <div
      className="flex items-center gap-2 tabular-nums"
      aria-label={`Current statement payment: ${payment.percent == null ? 'unavailable' : `${payment.label} paid`}`}
    >
      <StatementPaymentProgress
        progress={payment}
        className="inline-flex items-center gap-2"
        size={16}
        radius={6}
        indicatorClassName="stroke-indigo-ink"
      />
      {' '}
      <span className="inline-flex items-center gap-1 whitespace-nowrap">
        <span className="text-[var(--session-hover-description)]">of</span>{' '}
        <HugeiconsIcon
          icon={Invoice02Icon}
          size={16}
          strokeWidth={1.7}
          className="shrink-0 text-[var(--session-hover-description)]"
          aria-hidden
        />
        <CompactMoney amount={statement.statement_balance} currency={account.currency_code} />
      </span>
    </div>
  )
}

export function AccountHoverMetadata({ account, loadData = true }: { account: AccountResponse; loadData?: boolean }) {
  const kind =
    account.type === 'asset'
      ? 'Asset'
      : (ACCOUNT_KIND_OPTIONS.find((option) => option.value === account.type)?.label ??
        account.type)
  const network = CARD_NETWORK_OPTIONS.find((option) => option.value === account.card_network)
  return (
    <div className="flex flex-col gap-2 py-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="inline-flex items-center gap-1.5">
          <HugeiconsIcon
            icon={Layers01Icon}
            size={16}
            strokeWidth={1.7}
            className="text-[var(--session-hover-description)]"
            aria-hidden
          />
          {kind}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <CurrencyFlag
            code={account.currency_code}
            variant="small"
            appearance="picker"
          />
          {account.currency_code}
        </span>
        {network && network.value !== 'generic' && (
          <span className="inline-flex items-center gap-1.5">
            <InlineCardNetworkLogo network={network.value} />
            {network.label}
          </span>
        )}
      </div>
      {account.type === 'credit_card' && <CurrentStatementPayment account={account} loadData={loadData} />}
    </div>
  )
}
