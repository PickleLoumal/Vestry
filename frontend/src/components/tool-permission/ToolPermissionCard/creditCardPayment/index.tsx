import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import type { ReactNode } from 'react'
import type { ProposalItemView } from '../../proposals/types'
import { MoneyParts } from '../shared/MoneyParts'

const text = (value: unknown, fallback = '—') =>
  typeof value === 'string' && value.trim() ? value.trim() : fallback

// Proposal details serialize Decimal money as fixed-point strings. Convert only
// for display; execution continues to use the immutable decimal payload.
const number = (value: unknown) => {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value !== 'string' || !/^[+-]?\d+(?:\.\d+)?$/.test(value.trim())) return null
  const parsed = Number(value.trim())
  return Number.isFinite(parsed) ? parsed : null
}

const modeLabel = (value: unknown) => {
  if (value === 'full') return 'Full statement balance'
  if (value === 'minimum') return 'Minimum payment'
  if (value === 'custom') return 'Custom amount'
  return text(value)
}

const decisionLabel = (value: unknown) => {
  if (value === 'carry') return 'Carry remaining balance'
  if (value === 'overpay') return 'Record overpayment'
  if (value === 'reconcile') return 'Reconcile statement'
  return 'No adjustment'
}

const paymentKindLabel = (value: unknown) => {
  if (value === 'exact') return 'Exact remaining balance'
  if (value === 'under') return 'Below remaining balance'
  if (value === 'over') return 'Above remaining balance'
  return text(value)
}

function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-h-8 items-center justify-between gap-5 py-1 text-[13px]">
      <span className="shrink-0 text-zinc-500">{label}</span>
      <div className="min-w-0 text-right text-zinc-900">{children}</div>
    </div>
  )
}

export function CreditCardPaymentProposal({ item }: { item: ProposalItemView }) {
  const details = item.current_revision.details as Record<string, unknown>
  const paymentAmount = number(details.payment_amount)
  const fundingAmount = number(details.funding_amount)
  const paymentCurrency = text(details.payment_currency, '')
  const fundingCurrency = text(details.funding_currency, '')

  return (
    <section aria-label="Credit-card payment terms" className="flex flex-col">
      <div className="flex items-center justify-between gap-4 border-b border-zinc-100 pb-4">
        <AccountCardPill
          variant="account"
          size="sm"
          accountName={text(details.card_account)}
          network={text(details.card_network, '')}
          cardLast4={text(details.card_last4, '')}
        />
        {paymentAmount !== null ? (
          <MoneyParts
            amount={paymentAmount}
            currency={paymentCurrency}
            className="tabular-nums text-[18px]"
            integerClassName="font-medium"
          />
        ) : null}
      </div>
      <div className="divide-y divide-zinc-100 pt-2">
        <DetailRow label="Payment type">{modeLabel(details.mode)}</DetailRow>
        <DetailRow label="Payment result">{paymentKindLabel(details.payment_kind)}</DetailRow>
        <DetailRow label="Funding account">{text(details.funding_account)}</DetailRow>
        <DetailRow label="Amount debited">
          {fundingAmount !== null ? (
            <MoneyParts
              amount={fundingAmount}
              currency={fundingCurrency}
              className="tabular-nums"
            />
          ) : (
            '—'
          )}
        </DetailRow>
        <DetailRow label="Payment date">{text(details.payment_date)}</DetailRow>
        <DetailRow label="Statement due">{text(details.due_date)}</DetailRow>
        <DetailRow label="Balance handling">{decisionLabel(details.over_under_decision)}</DetailRow>
      </div>
    </section>
  )
}
