import { BalanceReconciliationPanel } from '@/components/accounts/BalanceReconciliationDialog'
import { VESTRY_CARD_SURFACE_CLASS, VestryCard } from '@/components/ui/VestryCard'
import { currencyInputStep } from '@/shared/currencyMoney'
import type { ProposalGroupView, ProposalItemView } from '../../proposals/types'
import { ProposalCardCarousel } from '../shared/ProposalCardCarousel'
import { ProposalStatusPill, proposalItemStatus } from '../shared/ProposalStatusPill'

const text = (value: unknown, fallback = '—') =>
  typeof value === 'string' && value.trim() ? value.trim() : fallback

export function AccountReconciliationProposal({
  item,
  status = item.status,
  framed = true,
}: {
  item: ProposalItemView
  status?: string
  framed?: boolean
}) {
  const details = item.current_revision.details as Record<string, unknown>
  const currency = text(details.currency, '')
  const targetBalance = text(details.target_balance, '')
  const balanceBefore = text(details.balance_before, '')
  const differenceAmount = text(details.difference_amount, '')
  const notes = text(details.notes, '')
  const adjustmentAmount = differenceAmount.replace(/^[+\-−]/, '')
  const adjustment =
    adjustmentAmount && !/^0(?:\.0+)?$/.test(adjustmentAmount)
      ? {
          direction: differenceAmount.startsWith('-')
            ? ('decrease' as const)
            : ('increase' as const),
          amount: adjustmentAmount,
        }
      : null
  const account = {
    id: text(details.account_id, 'account'),
    name: text(details.account_name),
    type: text(details.account_type, 'asset'),
    currency_code: currency,
    current_balance: Number(balanceBefore),
  }

  const content = (
    <section
      aria-label="Account reconciliation details"
      className="flex w-full flex-col tracking-[-0.01em] [font-family:var(--font-family-sans)]"
    >
      <BalanceReconciliationPanel
        id={`proposal-reconcile-${item.item_id}`}
        account={account}
        targetBalanceValue={targetBalance}
        currentBalanceInputValue={balanceBefore}
        currency={currency}
        inputStep={currencyInputStep(currency)}
        date={text(details.transaction_date)}
        note={notes}
        adjustment={adjustment}
        readOnly
        headerEnd={
          <ProposalStatusPill status={status} className="ml-3" />
        }
        onTargetBalanceChange={() => undefined}
        onDateChange={() => undefined}
        onNoteChange={() => undefined}
      />
    </section>
  )
  return framed ? <VestryCard>{content}</VestryCard> : content
}

/** Visual grouping keeps each account's original proposal and decision identity. */
export function AccountReconciliationProposalStack({ groups }: { groups: ProposalGroupView[] }) {
  const entries = groups.flatMap((group) =>
    [...group.items]
      .sort((a, b) => a.display_order - b.display_order)
      .map((item) => ({
        item_id: `${group.group_id}:${item.item_id}`,
        item,
        status: proposalItemStatus(item.status, group.status),
      }))
  )
  return (
    <div data-reconciliation-proposal-stack="">
      <ProposalCardCarousel
        items={entries}
        ariaLabel="Account reconciliations"
        itemLabel={({ item }) => text(item.current_revision.details.account_name)}
        expandOnHover
        cardClassName={`${VESTRY_CARD_SURFACE_CLASS} p-0`}
        renderItem={({ item, status }) => (
          <AccountReconciliationProposal
            item={item}
            status={status}
            framed={false}
          />
        )}
      />
    </div>
  )
}
