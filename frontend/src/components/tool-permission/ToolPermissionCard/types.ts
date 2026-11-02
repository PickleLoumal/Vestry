import type { ProposalGroupView } from '../proposals/types'
import type { ToolPermissionState } from '../types'
import type { BudgetAllocationPaletteName } from './budgetPlan/BudgetAllocationSankey'

export type PermissionCardProps = {
  permission: ToolPermissionState
  onDecision?: (callId: string, approved: boolean, answers?: Record<string, string>) => Promise<void> | void
  proposalGroup?: never
}

export type ProposalCardProps = {
  proposalGroup: ProposalGroupView
  messageId: number
  canAct: boolean
  budgetAllocationPalette?: BudgetAllocationPaletteName
  compactTransactionTable?: boolean
  /** Category groups share one card in the same answer. */
  categoryRowsOnly?: boolean
  /** A shared reconciliation stack renders details while this controller owns decisions. */
  hideDetails?: boolean
  /** The single approval surface above the chat composer. */
  decisionContainer?: HTMLElement | null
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
  ) => Promise<ProposalGroupView | void> | void
  permission?: never
  onDecision?: never
}

export type ToolPermissionCardProps = PermissionCardProps | ProposalCardProps
