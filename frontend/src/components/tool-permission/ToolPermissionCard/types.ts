import type { FactRow, VerifiedClaim } from '@/shared/api/streaming'
import type { ProposalGroupView } from '../proposals/types'
import type { ToolPermissionState } from '../types'
import type { BudgetAllocationPaletteName } from './budgetPlan/BudgetAllocationSankey'

export type PermissionCardProps = {
  permission: ToolPermissionState
  onDecision?: (callId: string, approved: boolean) => Promise<void> | void
  proposalGroup?: never
}

export type ProposalCardProps = {
  proposalGroup: ProposalGroupView
  messageId: number
  canAct: boolean
  facts?: FactRow[]
  verifiedClaims?: VerifiedClaim[]
  selectedFactId?: string | null
  budgetAllocationPalette?: BudgetAllocationPaletteName
  compactTransactionTable?: boolean
  hideActions?: boolean
  onFactSelect?: (factId: string) => void
  onApproveProposalGroup?: (
    messageId: number,
    groupId: string,
    version: number
  ) => Promise<void> | void
  onApproveProposalGroupItem?: (
    messageId: number,
    groupId: string,
    itemId: string,
    version: number,
    patch: Record<string, unknown>,
    supersedePendingSiblings: boolean
  ) => Promise<void> | void
  onRejectProposalGroup?: (
    messageId: number,
    groupId: string,
    version: number
  ) => Promise<void> | void
  onRejectProposalGroupItem?: (
    messageId: number,
    groupId: string,
    itemId: string,
    version: number
  ) => Promise<void> | void
  onEditProposalGroupItem?: (
    messageId: number,
    groupId: string,
    itemId: string,
    version: number,
    patch: Record<string, unknown>
  ) => Promise<void> | void
  permission?: never
  onDecision?: never
}

export type ToolPermissionCardProps = PermissionCardProps | ProposalCardProps
