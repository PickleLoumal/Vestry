import type { VariantProps } from 'class-variance-authority'

import type { badgeVariants } from '@/components/ui/badge'
import type { ProposalGroupView } from '../../proposals/types'
import type { ToolPermissionState } from '../../types'
import { humanizeKey } from './formatters'

export const permissionStatusLabel = (status: ToolPermissionState['status']): string => {
  switch (status) {
    case 'pending':
      return 'Pending approval'
    case 'denied':
      return 'Denied'
    case 'passthrough':
      return 'Bypassed'
    case 'allowed':
      return 'Authorized'
  }
}

export const permissionStatusBadgeClass = (status: ToolPermissionState['status']): string => {
  switch (status) {
    case 'pending':
      return 'border-border/80 bg-surface-soft text-strong'
    case 'denied':
      return 'border-border bg-muted/60 text-muted-foreground'
    case 'passthrough':
      return 'border-transparent bg-muted text-muted-foreground'
    case 'allowed':
      return 'border-transparent bg-secondary text-secondary-foreground'
  }
}

export const proposalStatusLabel = (status: string): string => {
  if (status === 'approved') return 'Approved'
  if (status === 'rejected') return 'Rejected'
  if (status === 'failed') return 'Failed'
  if (status === 'partially_approved') return 'Partially approved'
  if (status === 'expired') return 'Expired'
  return 'Pending review'
}

type ProposalBadgeVariant = NonNullable<VariantProps<typeof badgeVariants>['variant']>

export const proposalStatusBadgeVariant = (status: string): ProposalBadgeVariant => {
  if (status === 'approved') return 'secondary'
  if (status === 'rejected' || status === 'failed' || status === 'expired') return 'muted'
  if (status === 'partially_approved') return 'partial'
  return 'warning'
}

export const proposalKindLabel = (group: ProposalGroupView): string => {
  if (group.kind === 'transaction_batch') {
    return group.items.length > 1 ? 'Transaction batch' : 'Transaction proposal'
  }
  if (group.kind === 'transaction_change') return 'Transaction change'
  if (group.kind === 'budget_plan') return 'Budget plan'
  if (group.kind === 'create_subscription') return 'Subscription proposal'
  if (group.kind === 'category_change') return 'Category change'
  if (group.kind === 'subscription_change') return 'Subscription changes'
  if (group.kind === 'create_installment') return 'Installment proposal'
  if (group.kind === 'goal_definition') return 'Goal definition'
  if (group.kind === 'goal_lifecycle') return 'Goal lifecycle'
  if (group.kind === 'goal_funding_binding') return 'Goal funding binding'
  if (group.kind === 'goal_funds') return 'Goal funds proposal'
  if (group.kind === 'goal_archive') return 'Goal archive'
  if (group.kind === 'account_reconciliation') return 'Account reconciliation'
  return humanizeKey(group.kind)
}
