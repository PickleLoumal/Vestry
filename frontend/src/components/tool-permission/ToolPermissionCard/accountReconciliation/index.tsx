import { BalanceReconciliationPanel } from '@/components/accounts/BalanceReconciliationDialog'
import { VestryCard } from '@/components/ui/VestryCard'
import { currencyInputStep } from '@/shared/currencyMoney'
import type { ProposalItemView } from '../../proposals/types'

const text = (value: unknown, fallback = '—') =>
  typeof value === 'string' && value.trim() ? value.trim() : fallback

export function AccountReconciliationProposal({ item }: { item: ProposalItemView }) {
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

  return (
    <VestryCard>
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
          onTargetBalanceChange={() => undefined}
          onDateChange={() => undefined}
          onNoteChange={() => undefined}
        />
      </section>
    </VestryCard>
  )
}
