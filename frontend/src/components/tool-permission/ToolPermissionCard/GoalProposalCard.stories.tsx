import type { Meta, StoryObj } from '@storybook/react-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { TOOL_PERMISSION_LOOKUP_DATA, buildGoalDefinitionProposalGroup } from './fixtures'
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

const meta = {
  title: 'Goals/Goal proposal card',
  component: ToolPermissionCard,
  parameters: {
    layout: 'fullscreen',
  },
  decorators: [
    (Story) => (
      <QueryClientProvider client={queryClient}>
        <ToolPermissionCardLookupDataProvider value={TOOL_PERMISSION_LOOKUP_DATA}>
          <main className="vestry-compact-typography flex min-h-screen items-center justify-center bg-[#FBFBFC] px-6 py-12 font-sans text-zinc-950">
            <section className="w-full max-w-xl">
              <Story />
            </section>
          </main>
        </ToolPermissionCardLookupDataProvider>
      </QueryClientProvider>
    ),
  ],
} satisfies Meta<typeof ToolPermissionCard>

export default meta

type Story = StoryObj<typeof meta>

export const CashRunway: Story = {
  args: {
    proposalGroup: buildGoalDefinitionProposalGroup(),
    messageId: 42,
    canAct: true,
    hideActions: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const VirtualGoalAccount: Story = {
  args: {
    proposalGroup: buildGoalDefinitionProposalGroup('virtual'),
    messageId: 42,
    canAct: true,
    hideActions: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const ExistingAccount: Story = {
  args: {
    proposalGroup: buildGoalDefinitionProposalGroup('existing'),
    messageId: 42,
    canAct: true,
    hideActions: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}
