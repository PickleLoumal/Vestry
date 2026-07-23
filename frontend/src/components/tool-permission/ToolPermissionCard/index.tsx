import { ProposalGroupCard } from './controller'
import { PermissionRequestCard } from './permission'
import type { ToolPermissionCardProps } from './types'

export {
  ToolPermissionCardLookupDataProvider,
  type ToolPermissionCardLookupData,
} from './controller'
export type { ToolPermissionCardProps } from './types'
export {
  CompactDecisionRequestRow,
  PERMISSION_DECISION_VISIBLE_MS,
  type CompactDecisionPendingAction,
  PermissionDecisionPill,
  type PermissionDecisionOutcome,
} from './permission'

export const ToolPermissionCard = (props: ToolPermissionCardProps) => {
  if (props.proposalGroup !== undefined) {
    return <ProposalGroupCard {...props} />
  }
  return <PermissionRequestCard {...props} />
}
