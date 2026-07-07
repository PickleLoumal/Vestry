import { ProposalGroupCard } from './controller'
import { PermissionRequestCard } from './permission'
import type { ToolPermissionCardProps } from './types'

export {
  ToolPermissionCardLookupDataProvider,
  type ToolPermissionCardLookupData,
} from './controller'
export type { ToolPermissionCardProps } from './types'

export const ToolPermissionCard = (props: ToolPermissionCardProps) => {
  if (props.proposalGroup !== undefined) {
    return <ProposalGroupCard {...props} />
  }
  return <PermissionRequestCard {...props} />
}
