import { AccountCardDetailFace } from '@/components/accounts/AccountCardDetailFace'
import { MoneyParts } from '@/components/common/MoneyParts'
import type { AccountResponse } from '@/shared/api'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import type { ReactNode } from 'react'

export function AccountDetailsSidebar({ account }: { account: AccountResponse }) {
  const credit = account.type === 'credit_card' ? account.credit_card : null
  const money = (amount: number | null | undefined) =>
    typeof amount === 'number' ? (
      <MoneyParts
        amount={amount}
        currency={account.currency_code}
        options={currencyMoneyOptions(account.currency_code)}
      />
    ) : (
      '—'
    )
  const rows: { label: string; value: ReactNode }[] = [
    { label: 'Account', value: account.name },
    {
      label: 'Type',
      value:
        account.type === 'credit_card'
          ? 'Credit card'
          : account.type === 'liability'
            ? 'Liability'
            : 'Asset',
    },
    { label: 'Currency', value: account.currency_code },
    ...(account.card_network !== 'generic'
      ? [{ label: 'Network', value: account.card_network.toUpperCase() }]
      : []),
    ...(credit
      ? [
          { label: 'Issuer', value: credit.issuer || '—' },
          { label: 'Credit limit', value: money(credit.credit_limit) },
          { label: 'Available credit', value: money(credit.available_credit) },
          {
            label: 'Utilization',
            value: credit.utilization_pct == null ? '—' : `${credit.utilization_pct.toFixed(1)}%`,
          },
          { label: 'Current cycle forecast', value: money(credit.next_statement_amount) },
          { label: 'This cycle new', value: money(credit.next_statement_new_charges) },
          {
            label: 'Statement day',
            value: credit.statement_day == null ? '—' : `Day ${credit.statement_day}`,
          },
          {
            label: 'Payment due day',
            value: credit.payment_due_day == null ? '—' : `Day ${credit.payment_due_day}`,
          },
        ]
      : []),
  ]

  return (
    <aside aria-label="Account card and details" className="min-w-0 pt-6">
      <h2 className="mb-4 text-sm font-medium">Card information</h2>
      <div className="w-full max-w-[420px]">
        <AccountCardDetailFace key={account.id} account={account} />
      </div>
      <section
        aria-label="Card information"
        className="mt-6 overflow-hidden rounded-2xl border border-border-soft"
      >
        <dl className="divide-y divide-border-soft">
          {rows.map(({ label, value }) => (
            <div
              key={label}
              className="flex items-baseline justify-between gap-4 px-4 py-3 text-sm"
            >
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="min-w-0 break-words text-right tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
      </section>
    </aside>
  )
}
