import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import { Badge } from '@/components/ui/badge'
import { proposalStatusBadgeVariant, proposalStatusLabel } from '../shared/statusLabels'
import type { ProposalItemView } from '../../proposals/types'

const text = (value: unknown) => (typeof value === 'string' ? value : '')

export function StatementControlProposal({
  item,
  status = item.status,
}: {
  item: ProposalItemView
  status?: string
}) {
  const details = item.current_revision.details as Record<string, unknown>
  const enabled = details.enabled === true
  const reminders = details.control === 'reminders'
  const action = reminders
    ? enabled
      ? 'Enable statement reminders'
      : 'Disable statement reminders'
    : enabled
      ? 'Restore carry forward'
      : 'Disable carry forward'

  return (
    <section aria-label="Statement control" className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-4">
        <h3 className="min-w-0 text-lg font-semibold">
          <AccountMentionPill
            mention={{
              type: 'account',
              id: text(details.account_id),
              label_snapshot: text(details.account_name),
              account_type: 'credit_card',
              card_network: text(details.card_network),
              card_last4: text(details.card_last4),
            }}
            disabled={!text(details.account_id)}
          />
        </h3>
        {status !== 'pending' ? (
          <Badge variant={proposalStatusBadgeVariant(status)} size="sm" role="status">
            {proposalStatusLabel(status)}
          </Badge>
        ) : null}
      </div>
      <div className="border-t border-border-soft pt-4 text-[13px]">
        <p className="font-medium">{action}</p>
        <p className="mt-1 text-muted-foreground">
          Statement {text(details.closing_date)} · Due {text(details.due_date)}
        </p>
      </div>
    </section>
  )
}
