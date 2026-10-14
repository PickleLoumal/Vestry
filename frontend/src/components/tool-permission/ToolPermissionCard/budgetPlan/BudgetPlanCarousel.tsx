import { createPortal } from 'react-dom'

import type { ProposalItemView } from '../../proposals/types'
import { ProposalCardCarousel } from '../shared/ProposalCardCarousel'
import { ProposalStatusPill, proposalItemStatus } from '../shared/ProposalStatusPill'
import type { BudgetAllocationPaletteName } from './BudgetAllocationSankey'
import {
  BudgetPlanDecision,
  type BudgetPlanScope,
  budgetPlanScenarioTitle,
  renderBudgetPlanScenarioCard,
} from './index'

type BudgetPlanCarouselProps = {
  decisionContainer?: HTMLElement | null
  items: ProposalItemView[]
  approveScenario: (item: ProposalItemView, scope: Exclude<BudgetPlanScope, ''>) => Promise<void>
  rejectScenario: (item: ProposalItemView) => Promise<void>
  pendingItemId: string | null
  pendingItemAction: 'approve' | 'reject' | null
  canApproveItem: boolean
  canRejectItem: boolean
  categoryLabelById: ReadonlyMap<string, string>
  allocationPalette?: BudgetAllocationPaletteName
  groupStatus?: string
}

export const BudgetPlanCarousel = ({
  items,
  decisionContainer,
  approveScenario,
  rejectScenario,
  pendingItemId,
  pendingItemAction,
  canApproveItem,
  canRejectItem,
  categoryLabelById,
  allocationPalette,
  groupStatus = 'pending',
}: BudgetPlanCarouselProps) => (
  <ProposalCardCarousel
    items={items}
    ariaLabel="Budget plan scenarios"
    itemLabel={budgetPlanScenarioTitle}
    renderItem={(item) =>
      renderBudgetPlanScenarioCard(
        item,
        categoryLabelById,
        allocationPalette,
        <ProposalStatusPill status={proposalItemStatus(item.status, groupStatus)} />
      )
    }
    renderActions={(item) =>
      decisionContainer
        ? createPortal(
            <BudgetPlanDecision
              key={item.item_id}
              item={item}
              approveScenario={approveScenario}
              rejectScenario={rejectScenario}
              pendingItemId={pendingItemId}
              pendingItemAction={pendingItemAction}
              canApproveItem={canApproveItem}
              canRejectItem={canRejectItem}
            />,
            decisionContainer
          )
        : null
    }
  />
)
