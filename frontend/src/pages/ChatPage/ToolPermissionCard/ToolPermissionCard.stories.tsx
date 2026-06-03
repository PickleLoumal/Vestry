import type { Meta, StoryObj } from '@storybook/react-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import type { ToolPermissionState } from '../types'
import { BUDGET_ALLOCATION_COLOR_PALETTES } from './budgetPlan/BudgetAllocationSankey'
import {
  PROPOSAL_FACTS,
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
            <div className="mx-auto w-full max-w-4xl">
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

export const ReadOnlyApproved: Story = {
  args: {
    proposalGroup: readonlyTransactionGroup,
    messageId: 42,
    canAct: false,
  },
}
