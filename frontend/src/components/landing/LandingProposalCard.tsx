import { cn } from '@/lib/utils'
import type { ProposalGroupView, ProposalItemView } from '@/pages/ChatPage/proposals/types'

function actionLabel(actionType: string): string {
  switch (actionType) {
    case 'create_transaction':
      return 'Transaction'
    case 'create_installment':
      return 'Installment'
    case 'create_subscription':
      return 'Subscription'
    case 'create_goal':
      return 'Goal'
    case 'save_budget_plan':
      return 'Budget plan'
    default:
      return actionType.replaceAll('_', ' ')
  }
}

function moneyValue(item: ProposalItemView): string | null {
  const { payload, details } = item.current_revision
  const amount =
    typeof payload.amount === 'number'
      ? payload.amount
      : typeof payload.total_amount === 'number'
        ? payload.total_amount
        : typeof details.total_amount === 'number'
          ? details.total_amount
          : null
  if (amount === null) return null

  const currency =
    typeof payload.currency === 'string'
      ? payload.currency
      : typeof details.currency === 'string'
        ? details.currency
        : 'HKD'
  return `${currency} ${amount.toLocaleString('en-HK')}`
}

function detailRows(item: ProposalItemView): string[] {
  const { payload, details } = item.current_revision
  const rows = [
    details.type_display,
    details.category_display,
    details.accounts_display,
    details.date_display,
    details.month,
    payload.frequency,
  ]
    .filter((value): value is string => typeof value === 'string' && value.trim().length > 0)
    .slice(0, 3)

  if (rows.length > 0) return rows
  if (typeof details.rationale === 'string') return [details.rationale]
  if (typeof payload.description === 'string') return [payload.description]
  return []
}

function ProposalRow({ item }: { item: ProposalItemView }) {
  const amount = moneyValue(item)
  const details = detailRows(item)

  return (
    <li className="border-t border-zinc-100 py-4 first:border-t-0 first:pt-0 last:pb-0">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-zinc-100 px-2 py-1 text-[10px] font-medium leading-none tracking-normal text-zinc-600">
              {actionLabel(item.action_type)}
            </span>
            <h4 className="text-[14px] font-medium leading-snug tracking-tight text-zinc-950">
              {item.current_revision.summary}
            </h4>
          </div>
          {details.length > 0 ? (
            <p className="mt-2 line-clamp-2 text-[12px] leading-snug tracking-tight text-zinc-500">
              {details.join(' · ')}
            </p>
          ) : null}
        </div>
        {amount ? (
          <span className="shrink-0 text-[13px] leading-none tracking-tight text-zinc-700 tabular-nums">
            {amount}
          </span>
        ) : null}
      </div>
    </li>
  )
}

export function LandingProposalCard({
  proposalGroup,
  className,
}: {
  proposalGroup: ProposalGroupView
  className?: string
}) {
  const items = [...proposalGroup.items].sort((a, b) => a.display_order - b.display_order)

  return (
    <article
      className={cn(
        'rounded-[18px] border border-zinc-200 bg-white p-5 shadow-[0_18px_50px_-34px_rgba(0,0,0,0.35)]',
        className
      )}
    >
      <header className="flex items-start justify-between gap-4 border-b border-zinc-100 pb-4">
        <div className="min-w-0">
          <p className="text-[12px] font-medium leading-none tracking-normal text-zinc-500">
            Ledger action
          </p>
          <h3 className="mt-2 text-[18px] font-medium leading-tight tracking-tight text-zinc-950">
            {proposalGroup.title}
          </h3>
          <p className="mt-1 text-[13px] leading-snug tracking-tight text-zinc-500">
            {proposalGroup.summary}
          </p>
        </div>
        <span className="shrink-0 rounded-full bg-zinc-950 px-2.5 py-1 text-[11px] font-medium leading-none tracking-normal text-white">
          Modeled
        </span>
      </header>
      <ul className="mt-4">
        {items.map((item) => (
          <ProposalRow key={item.item_id} item={item} />
        ))}
      </ul>
    </article>
  )
}
