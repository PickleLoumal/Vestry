import { VestryDecisionPill } from '@/components/ui/VestryDecisionBar'
import { badgeVariants } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { proposalStatusBadgeVariant, proposalStatusLabel } from './statusLabels'

export function proposalItemStatus(itemStatus: string, groupStatus: string): string {
  return itemStatus === 'pending' && !['pending', 'partially_approved'].includes(groupStatus)
    ? groupStatus
    : itemStatus
}

export function ProposalStatusPill({
  status,
  className,
}: {
  status: string
  className?: string
}) {
  if (status === 'pending') return null
  if (status === 'approved' || status === 'rejected') {
    return (
      <VestryDecisionPill
        outcome={status === 'approved' ? 'authorized' : 'declined'}
        authorizedLabel="Approved"
        declinedLabel="Rejected"
        className={cn('shrink-0', className)}
      />
    )
  }
  return (
    <output
      className={cn(
        badgeVariants({ variant: proposalStatusBadgeVariant(status), size: 'sm' }),
        'shrink-0',
        className
      )}
      aria-label={proposalStatusLabel(status)}
    >
      {proposalStatusLabel(status)}
    </output>
  )
}
