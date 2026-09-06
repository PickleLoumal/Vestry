import {
  ToolPermissionCard,
  ToolPermissionCardLookupDataProvider,
} from '@/components/tool-permission/ToolPermissionCard'
import type { ProposalCardProps } from '@/components/tool-permission/ToolPermissionCard/types'
import { DEMO_LOOKUP_DATA } from './mockData'

/** Public demos own their time and lookup data independently of a signed-in actor. */
export function DemoProposalCard(props: ProposalCardProps) {
  return (
    <ToolPermissionCardLookupDataProvider value={DEMO_LOOKUP_DATA}>
      <ToolPermissionCard {...props} />
    </ToolPermissionCardLookupDataProvider>
  )
}
