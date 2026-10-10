import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import { Badge } from '@/components/ui/badge'
import { proposalStatusBadgeVariant, proposalStatusLabel } from '../shared/statusLabels'
import type { ReactNode } from 'react'
import type { ProposalItemView } from '../../proposals/types'
import { MoneyParts } from '@/components/common/MoneyParts'

const text = (value: unknown, fallback = '—') =>
  typeof value === 'string' && value.trim() ? value.trim() : fallback

// Keep Decimal strings intact through display; never round them through Number.
const amount = (value: unknown): number | string | null => {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  return typeof value === 'string' && /^[+-]?\d+(?:\.\d+)?$/.test(value.trim())
    ? value.trim()
    : null
}

const modeLabel = (value: unknown) => {
  if (value === 'full') return 'Full statement balance'
  if (value === 'minimum') return 'Minimum payment'
  if (value === 'custom') return 'Custom amount'
  return text(value)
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
      <span className="shrink-0 text-muted-foreground">{label}</span>
      <div className="min-w-0 text-right text-foreground">{children}</div>
    </div>
  )
}

export function CreditCardPaymentProposal({
  item,
  status = item.status,
}: {
  item: ProposalItemView
  status?: string
}) {
  const details = item.current_revision.details as Record<string, unknown>
  const paymentAmount = amount(details.payment_amount)
  const fundingAmount = amount(details.funding_amount)
  const paymentCurrency = text(details.payment_currency, '')
  const fundingCurrency = text(details.funding_currency, '')

  return (
    <section aria-label="Credit-card payment terms" className="flex flex-col">
      <div className="flex items-center justify-between gap-4 border-b border-border-soft pb-4">
        <h3 className="min-w-0 text-lg font-semibold leading-snug tracking-tight text-foreground">
          <AccountMentionPill
            mention={{
              type: 'account',
              id: text(details.card_account_id, ''),
              label_snapshot: text(details.card_account),
              account_type: 'credit_card',
              currency_code: paymentCurrency,
              card_network: text(details.card_network, ''),
              card_last4: text(details.card_last4, ''),
            }}
            disabled={!text(details.card_account_id, '')}
          />
        </h3>
        <div className="flex shrink-0 items-center gap-3">
          {paymentAmount !== null ? (
            <MoneyParts
              amount={paymentAmount}
              currency={paymentCurrency}
              options={currencyMoneyOptions(paymentCurrency)}
              className="tabular-nums text-[18px]"
              integerClassName="font-medium"
            />
          ) : null}
          {status !== 'pending' ? (
            <Badge
              variant={proposalStatusBadgeVariant(status)}
              size="sm"
              role="status"
              aria-label={proposalStatusLabel(status)}
            >
              {proposalStatusLabel(status)}
            </Badge>
          ) : null}
        </div>
      </div>
      <div className="divide-y divide-border-soft pt-2">
        <DetailRow label="Funding account">
          <AccountMentionPill
            mention={{
              type: 'account',
              id: text(details.funding_account_id, ''),
              label_snapshot: text(details.funding_account),
              account_type: 'asset',
              currency_code: fundingCurrency,
            }}
            disabled={!text(details.funding_account_id, '')}
          />
        </DetailRow>
        <DetailRow label="Payment type">{modeLabel(details.mode)}</DetailRow>
        <DetailRow label="Payment result">{paymentKindLabel(details.payment_kind)}</DetailRow>
        <DetailRow label="Amount debited">
          {fundingAmount !== null ? (
            <MoneyParts
              amount={fundingAmount}
              currency={fundingCurrency}
              options={currencyMoneyOptions(fundingCurrency)}
              className="tabular-nums"
            />
          ) : (
            '—'
          )}
        </DetailRow>
        <DetailRow label="Payment date">{text(details.payment_date)}</DetailRow>
        <DetailRow label="Statement due">{text(details.due_date)}</DetailRow>
      </div>
    </section>
  )
}
