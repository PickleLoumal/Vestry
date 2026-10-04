import { cn } from '@/lib/utils'
import type { AccountCreateRequest } from '@/shared/api'
import type { ReactNode } from 'react'
import { AccountLabelWithLast4 } from './AccountLabelWithLast4'
import {
  ACCOUNT_DEBT_CLASS_OPTIONS,
  ACCOUNT_KIND_OPTIONS,
  ACCOUNT_LIQUIDITY_CLASS_OPTIONS,
  CARD_NETWORK_OPTIONS,
} from './accountClassification'

function SummaryRow({
  label,
  children,
  emphasized = false,
}: {
  label: string
  children: ReactNode
  emphasized?: boolean
}) {
  return (
    <div
      className={cn(
        'vestry-type-normal flex items-baseline justify-between gap-4 py-2 [&+&]:border-t',
        emphasized && 'font-semibold'
      )}
    >
      <dt className={emphasized ? 'text-foreground' : 'text-muted-foreground'}>{label}</dt>
      <dd
        className={cn(
          'min-w-0 text-right text-foreground',
          emphasized ? 'font-semibold' : 'font-medium'
        )}
      >
        {children}
      </dd>
    </div>
  )
}

export function AccountConfirmationSummary({ account }: { account: AccountCreateRequest }) {
  const kind = account.account_type ?? 'asset'
  const balance = String(account.opening_balance ?? '0')
  return (
    <dl className="flex flex-col">
      <SummaryRow label="Account">{account.name}</SummaryRow>
      <SummaryRow label="Type">
        {ACCOUNT_KIND_OPTIONS.find((option) => option.value === kind)?.label}
      </SummaryRow>
      {kind === 'asset' ? (
        <SummaryRow label="Liquidity">
          {
            ACCOUNT_LIQUIDITY_CLASS_OPTIONS.find(
              (option) => option.value === (account.liquidity_class ?? 'unclassified')
            )?.label
          }
        </SummaryRow>
      ) : null}
      {kind === 'liability' ? (
        <SummaryRow label="Debt type">
          {
            ACCOUNT_DEBT_CLASS_OPTIONS.find(
              (option) => option.value === (account.debt_class ?? 'unclassified')
            )?.label
          }
        </SummaryRow>
      ) : null}
      <SummaryRow label="Card">
        <AccountLabelWithLast4 last4={account.card_last4}>
          <span>
            {
              CARD_NETWORK_OPTIONS.find(
                (option) => option.value === (account.card_network ?? 'generic')
              )?.label
            }
          </span>
        </AccountLabelWithLast4>
      </SummaryRow>
      <SummaryRow label="Currency">{account.currency_code}</SummaryRow>
      {kind === 'credit_card' && account.credit_card ? (
        <>
          <SummaryRow label="Statement day">{account.credit_card.statement_day}</SummaryRow>
          <SummaryRow label="Payment due day">{account.credit_card.payment_due_day}</SummaryRow>
        </>
      ) : null}
      <SummaryRow label={kind === 'credit_card' ? 'Current owed' : 'Balance'} emphasized>
        <span className="tabular-nums">
          {kind === 'credit_card' ? balance.replace(/^-/, '') : balance} {account.currency_code}
        </span>
      </SummaryRow>
    </dl>
  )
}
