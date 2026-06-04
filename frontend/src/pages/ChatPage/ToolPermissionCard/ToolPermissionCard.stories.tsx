import type { Meta, StoryObj } from '@storybook/react-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useMemo, useState } from 'react'

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { FactRow } from '@/shared/api/streaming'
import type { ProposalGroupView, ProposalItemView } from '../proposals/types'
import type { ToolPermissionState } from '../types'
import { BUDGET_ALLOCATION_COLOR_PALETTES } from './budgetPlan/BudgetAllocationSankey'
import {
  type BudgetPlanScope as BudgetPlanLegacyScope,
  budgetPlanScenarioTitle as budgetPlanLegacyScenarioTitle,
  renderBudgetPlanScenarioCard as renderBudgetPlanLegacyScenarioCard,
} from './budgetPlan/BudgetPlanLegacy.storybook'
import {
  PROPOSAL_FACTS,
  TOOL_PERMISSION_CATEGORIES,
  TOOL_PERMISSION_LOOKUP_DATA,
  buildBudgetPlanProposalGroup,
  buildInstallmentProposalGroup,
  buildInterleavedMixedProposalGroup,
  buildMixedProposalGroup,
  buildProposalGroup,
  buildSubscriptionChangeProposalGroup,
  buildSubscriptionRefChangeProposalGroup,
} from './fixtures'
import { ToolPermissionCard, ToolPermissionCardLookupDataProvider } from './index'
import { proposalStatusBadgeVariant, proposalStatusLabel } from './shared/statusLabels'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: Number.POSITIVE_INFINITY,
    },
  },
})

const noop = async () => undefined

const permission: ToolPermissionState = {
  callId: 'call_1',
  toolName: 'propose_transaction',
  arguments: { amount: 450, currency: 'CNY', description: 'Visa fee' },
  decision: 'ask',
  status: 'pending',
  reason: 'Needs approval',
  matchedRule: 'manual_review',
}

const readonlyTransactionGroup = buildProposalGroup(['固定支出'])
readonlyTransactionGroup.status = 'approved'
readonlyTransactionGroup.approved_at = '2026-04-13T00:10:00Z'
readonlyTransactionGroup.items = readonlyTransactionGroup.items.map((item) => ({
  ...item,
  status: 'approved',
}))

const BudgetPlanLegacyStoryCard = ({
  proposalGroup,
  canAct,
  facts,
}: {
  proposalGroup: ProposalGroupView
  canAct: boolean
  facts: FactRow[]
}) => {
  const [pendingBudgetItemId, setPendingBudgetItemId] = useState<string | null>(null)
  const [budgetPlanScopes, setBudgetPlanScopes] = useState<Record<string, BudgetPlanLegacyScope>>(
    {}
  )
  const [activeBudgetItemId, setActiveBudgetItemId] = useState<string | null>(null)
  const items = useMemo(
    () => [...proposalGroup.items].sort((a, b) => a.display_order - b.display_order),
    [proposalGroup.items]
  )
  const activeBudgetItem =
    items.find((item) => item.item_id === activeBudgetItemId) ?? items[0] ?? null
  const inlineFactCtx = useMemo(
    () => ({
      factLookup: new Map(facts.map((fact) => [fact.id, fact])),
      claimLookup: new Map(),
    }),
    [facts]
  )
  const categoryLabelById = useMemo(
    () => new Map(TOOL_PERMISSION_CATEGORIES.map((category) => [category.id, category.name])),
    []
  )

  const approveScenario = async (item: ProposalItemView) => {
    const scope = budgetPlanScopes[item.item_id]
    if (scope !== 'this_month' && scope !== 'from_month') return

    setPendingBudgetItemId(item.item_id)
    setPendingBudgetItemId(null)
  }

  return (
    <Card className="overflow-hidden rounded-[18px] border-transparent bg-card shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_10px_24px_rgba(0,0,0,0.04)]">
      <CardHeader className="flex flex-col gap-0 p-0">
        <div className="flex items-start justify-between gap-4 px-6 pb-5 pt-6">
          <div className="flex min-w-0 flex-col gap-1">
            <CardTitle className="text-balance text-lg font-semibold leading-snug tracking-tight text-foreground">
              Proposal
            </CardTitle>
          </div>
          <Badge
            variant={proposalStatusBadgeVariant(proposalGroup.status)}
            size="sm"
            className="shrink-0"
          >
            {proposalStatusLabel(proposalGroup.status)}
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-0 p-0">
        <div className="overflow-x-auto px-6 pb-5">
          <div className="flex flex-col gap-4">
            {items.length > 1 ? (
              <div
                className="flex flex-wrap items-center gap-1.5"
                role="tablist"
                aria-label="Budget plan scenarios"
              >
                {items.map((item) => {
                  const active = item.item_id === activeBudgetItem?.item_id
                  return (
                    <button
                      key={item.item_id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      className={cn(
                        'h-7 rounded-md border px-2.5 text-[11px] transition-colors',
                        active
                          ? 'border-foreground bg-foreground text-background'
                          : 'border-border bg-background text-muted-foreground hover:bg-muted/60 hover:text-foreground'
                      )}
                      onClick={() => setActiveBudgetItemId(item.item_id)}
                    >
                      {budgetPlanLegacyScenarioTitle(item)}
                    </button>
                  )
                })}
              </div>
            ) : null}
            <div className="relative pb-6">
              {items.length > 1 ? (
                <>
                  <div className="absolute inset-x-4 bottom-3 top-3 rounded-lg border border-border/25 bg-muted/30" />
                  <div className="absolute inset-x-8 bottom-0 top-6 rounded-lg border border-border/20 bg-muted/15" />
                </>
              ) : null}
              <div className="relative z-10 rounded-lg border border-border/55 bg-card px-4 shadow-[0_1px_2px_rgba(0,0,0,0.025)]">
                {activeBudgetItem
                  ? renderBudgetPlanLegacyScenarioCard(
                      activeBudgetItem,
                      budgetPlanScopes[activeBudgetItem.item_id] ?? '',
                      (scope) =>
                        setBudgetPlanScopes((current) => ({
                          ...current,
                          [activeBudgetItem.item_id]: scope,
                        })),
                      approveScenario,
                      pendingBudgetItemId,
                      canAct && proposalGroup.status === 'pending',
                      categoryLabelById,
                      inlineFactCtx
                    )
                  : null}
              </div>
            </div>
          </div>
        </div>
      </CardContent>
      <div className="flex flex-wrap items-center justify-end gap-1.5 bg-background px-6 pb-[22px] pt-2">
        <button
          type="button"
          className="h-7 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
        >
          Reject all
        </button>
      </div>
    </Card>
  )
}

const meta = {
  title: 'Chat/ToolPermissionCard',
  component: ToolPermissionCard,
  parameters: {
    layout: 'fullscreen',
  },
  decorators: [
    (Story) => (
      <QueryClientProvider client={queryClient}>
        <ToolPermissionCardLookupDataProvider value={TOOL_PERMISSION_LOOKUP_DATA}>
          <div className="min-h-screen bg-zinc-100 px-6 py-8">
            <div className="mx-auto w-full max-w-3xl">
              <Story />
            </div>
          </div>
        </ToolPermissionCardLookupDataProvider>
      </QueryClientProvider>
    ),
  ],
} satisfies Meta<typeof ToolPermissionCard>

export default meta

type Story = StoryObj<typeof meta>

export const AuthorizationRequest: Story = {
  args: {
    permission,
    onDecision: noop,
  },
}

export const TransactionMissingTag: Story = {
  args: {
    proposalGroup: buildProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const TransactionTagged: Story = {
  args: {
    proposalGroup: buildProposalGroup(['固定支出']),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const MixedTransactions: Story = {
  args: {
    proposalGroup: buildMixedProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const InterleavedMixedTransactions: Story = {
  args: {
    proposalGroup: buildInterleavedMixedProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const Installment: Story = {
  args: {
    proposalGroup: buildInstallmentProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const SubscriptionChanges: Story = {
  args: {
    proposalGroup: buildSubscriptionChangeProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const SubscriptionReferenceChange: Story = {
  args: {
    proposalGroup: buildSubscriptionRefChangeProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const BudgetPlan: Story = {
  argTypes: {
    budgetAllocationPalette: {
      control: 'select',
      options: Object.keys(BUDGET_ALLOCATION_COLOR_PALETTES),
    },
  },
  args: {
    proposalGroup: buildBudgetPlanProposalGroup(),
    messageId: 42,
    canAct: true,
    facts: PROPOSAL_FACTS,
    budgetAllocationPalette: 'earth',
    onApproveProposalGroup: noop,
    onApproveProposalGroupItem: noop,
    onRejectProposalGroup: noop,
    onRejectProposalGroupItem: noop,
    onEditProposalGroupItem: noop,
  },
}

export const BudgetPlanLegacy: Story = {
  render: () => (
    <div className="relative left-1/2 w-[56rem] -translate-x-1/2">
      <BudgetPlanLegacyStoryCard
        proposalGroup={buildBudgetPlanProposalGroup()}
        canAct
        facts={PROPOSAL_FACTS}
      />
    </div>
  ),
}

export const ReadOnlyApproved: Story = {
  args: {
    proposalGroup: readonlyTransactionGroup,
    messageId: 42,
    canAct: false,
  },
}
