import type { Meta, StoryObj } from '@storybook/react-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useEffect, useState } from 'react'

import {
  VESTRY_DECISION_VISIBLE_MS,
  type VestryDecisionOutcome,
  VestryDecisionPill,
} from '@/components/ui/VestryDecisionBar'
import { ChatInput } from './ChatInput'
import { ThinkingBlock, ToolActivityRow } from './ThinkingBlock'
import { ThinkingTimelineRow } from './ThinkingTimelineRow'
import { ToolPermissionCard } from './ToolPermissionCard'
import type { ChatMention } from './mentions/types'
import type { RunTimelineItem, ToolPermissionState } from './types'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: Number.POSITIVE_INFINITY,
    },
  },
})

const completedTool = ({
  callId,
  toolName,
  displayName,
  durationMs,
  detail,
}: {
  callId: string
  toolName: string
  displayName: string
  durationMs: number
  detail: string
}): Extract<RunTimelineItem, { kind: 'tool' }> => ({
  kind: 'tool',
  callId,
  toolName,
  step: {
    type: 'log',
    agent: 'orchestrator',
    action: `Completed ${toolName}`,
    elapsed_ms: durationMs,
    metadata: {
      tool: toolName,
      call_id: callId,
      status: 'success',
      duration_ms: durationMs,
      reasoning: detail,
      display: {
        schema_version: 2,
        user_facing_name: displayName,
        group: 'financial_context',
        collapse_kind: 'read',
        result_kind: 'text',
        transparent_wrapper: false,
        render_grouped: false,
        hidden: false,
        state: 'success',
        label: detail,
        capability_kind: 'read',
        interaction_kind: 'none',
        activity_surface: 'work',
        result_surface: 'work',
      },
    },
  },
})

const exampleTimeline: RunTimelineItem[] = [
  {
    kind: 'commentary',
    itemId: 'commentary-plan',
    phase: 'commentary',
    status: 'completed',
    text: 'I’ll reconcile the account position, recent cash flow, and recurring commitments before drawing a conclusion.',
  },
  completedTool({
    callId: 'call-financial-position',
    toolName: 'ledger_financial_position_read',
    displayName: 'Financial position',
    durationMs: 420,
    detail: 'Loaded balances across 4 active accounts',
  }),
  {
    kind: 'commentary',
    itemId: 'commentary-cash-flow',
    phase: 'commentary',
    status: 'completed',
    text: 'The balance snapshot is clear. Next I’m checking whether the recent surplus is stable or driven by a one-off month.',
  },
  completedTool({
    callId: 'call-cash-flow',
    toolName: 'ledger_cash_flow_read',
    displayName: 'Cash flow history',
    durationMs: 610,
    detail: 'Compared income and spending over the last 6 months',
  }),
  completedTool({
    callId: 'call-commitments',
    toolName: 'subscription_commitments_read',
    displayName: 'Recurring commitments',
    durationMs: 350,
    detail: 'Reviewed 8 active subscriptions and upcoming payments',
  }),
  {
    kind: 'thinking',
    itemId: 'thinking-synthesis',
    status: 'streaming',
    durationMs: 2_800,
    text: [
      'The account balances provide enough liquidity for the near term.',
      'Recent cash flow is positive in four of the last six months, so I should avoid treating the strongest month as the baseline.',
      'Recurring commitments reduce the usable monthly surplus; the recommendation should preserve a buffer before allocating the remainder.',
    ].join('\n\n'),
  },
  {
    kind: 'commentary',
    itemId: 'commentary-synthesis',
    phase: 'commentary',
    status: 'streaming',
    text: 'I have the evidence I need and I’m turning it into a concise recommendation.',
  },
]

const AGENT_ACTIVITY_STATES = ['searching', 'thinking', 'solving'] as const

const animationDemoPermission: ToolPermissionState = {
  callId: 'storybook-profile-permission',
  toolName: 'dream_profile_commit',
  arguments: {
    base_revision_id: 'storybook-revision',
    evidence_refs: ['financial_position.savings_rate_percent'],
    operations: [{ op: 'replace', path: '/financial_position' }],
    snapshot_id: 'storybook-snapshot',
  },
  decision: 'ask',
  status: 'pending',
  reason: 'This tool can modify state and requires approval before execution.',
  matchedRule: 'mutating-tool',
}

const meta = {
  title: 'Chat/ThinkingBlock',
  component: ThinkingBlock,
  parameters: {
    layout: 'fullscreen',
  },
  decorators: [
    (Story) => (
      <QueryClientProvider client={queryClient}>
        <div className="h-screen bg-white">
          <Story />
        </div>
      </QueryClientProvider>
    ),
  ],
} satisfies Meta<typeof ThinkingBlock>

export default meta

type Story = StoryObj<typeof meta>

function ExampleWorkingChainPreview() {
  const [input, setInput] = useState('')
  const [mentions, setMentions] = useState<ChatMention[]>([])
  const [model, setModel] = useState('glm-5.2')
  const [showAfterSurface, setShowAfterSurface] = useState(true)
  const [agentOrbStateIndex, setAgentOrbStateIndex] = useState(0)
  const [keepAuthorizedVisible, setKeepAuthorizedVisible] = useState(false)
  const [isAgentActivityResumeDelayed, setIsAgentActivityResumeDelayed] = useState(false)
  const [permissionStage, setPermissionStage] = useState<
    'agent' | 'permission' | VestryDecisionOutcome | 'dismissed'
  >('agent')
  const prefersReducedMotion = useReducedMotion()
  const agentActivityState = AGENT_ACTIVITY_STATES[agentOrbStateIndex] ?? AGENT_ACTIVITY_STATES[0]

  useEffect(() => {
    if (permissionStage !== 'authorized' && permissionStage !== 'declined') return
    if (permissionStage === 'authorized' && keepAuthorizedVisible) return
    const timeoutId = window.setTimeout(() => {
      setPermissionStage('dismissed')
      setIsAgentActivityResumeDelayed(true)
    }, VESTRY_DECISION_VISIBLE_MS)
    return () => window.clearTimeout(timeoutId)
  }, [keepAuthorizedVisible, permissionStage])

  useEffect(() => {
    if (!isAgentActivityResumeDelayed) return
    const timeoutId = window.setTimeout(
      () => setIsAgentActivityResumeDelayed(false),
      prefersReducedMotion ? 180 : 280
    )
    return () => window.clearTimeout(timeoutId)
  }, [isAgentActivityResumeDelayed, prefersReducedMotion])

  return (
    <div className="vestry-compact-typography vestry-chat-typography vestry-text-primary relative h-full min-h-0 overflow-hidden bg-white [font-family:var(--font-family-sans)]">
      <div className="absolute top-4 right-4 z-[60] flex items-center gap-2">
        <button
          type="button"
          aria-pressed={showAfterSurface}
          onClick={() => setShowAfterSurface((current) => !current)}
          className="rounded-full bg-white px-3 py-1.5 text-[12px] font-medium text-zinc-600 shadow-[0_1px_2px_rgba(0,0,0,0.024),0_0_0_1px_rgba(0,0,0,0.06)] transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
        >
          Surface · {showAfterSurface ? 'After' : 'Before'}
        </button>
        <button
          type="button"
          onClick={() =>
            setAgentOrbStateIndex((current) => (current + 1) % AGENT_ACTIVITY_STATES.length)
          }
          className="rounded-full bg-white px-3 py-1.5 text-[12px] font-medium text-zinc-600 shadow-[0_1px_2px_rgba(0,0,0,0.024),0_0_0_1px_rgba(0,0,0,0.06)] transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
        >
          Orb · {agentActivityState}
        </button>
        <button
          type="button"
          aria-pressed={keepAuthorizedVisible}
          onClick={() => setKeepAuthorizedVisible((current) => !current)}
          className="rounded-full bg-white px-3 py-1.5 text-[12px] font-medium text-zinc-600 shadow-[0_1px_2px_rgba(0,0,0,0.024),0_0_0_1px_rgba(0,0,0,0.06)] transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
        >
          Authorized · {keepAuthorizedVisible ? 'Persistent' : '1s'}
        </button>
        <button
          type="button"
          onClick={() => {
            setIsAgentActivityResumeDelayed(false)
            setPermissionStage((current) => (current === 'agent' ? 'permission' : 'agent'))
          }}
          className="rounded-full bg-white px-3 py-1.5 text-[12px] font-medium text-zinc-600 shadow-[0_1px_2px_rgba(0,0,0,0.024),0_0_0_1px_rgba(0,0,0,0.06)] transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
        >
          {permissionStage === 'agent' ? 'Play permission flow' : 'Reset permission flow'}
        </button>
      </div>
      <div className="absolute inset-0 overflow-y-auto scrollbar-hide">
        <div className="px-8 pt-16 pb-40 md:px-16">
          <div className="mx-auto w-full max-w-3xl">
            <ThinkingBlock
              steps={[]}
              runTimeline={exampleTimeline}
              messageScopeId="storybook-example-working-chain"
              startTime={Date.now() - 4_800}
              isComplete={false}
              collapseOnComplete={false}
              renderRunItem={(item, context) => {
                if (item.kind === 'thinking') {
                  return <ThinkingTimelineRow item={item} isActive={context.isActive} />
                }
                if (
                  item.kind === 'tool' ||
                  item.kind === 'activity' ||
                  item.kind === 'verification'
                ) {
                  return <ToolActivityRow step={item.step} isActive={context.isActive} />
                }
                return null
              }}
            />
          </div>
        </div>
      </div>
      <div
        className={`${showAfterSurface ? '' : 'chat-input-before-surface '}pointer-events-none absolute right-0 bottom-0 left-0 z-50 isolate flex flex-col items-center px-8 pt-20 pb-4 md:px-16`}
      >
        <div
          className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-white via-white/95 to-transparent"
          aria-hidden
        />
        <div className="pointer-events-auto relative z-[1] w-full max-w-3xl">
          <AnimatePresence mode="wait">
            {permissionStage === 'permission' ? (
              <motion.div
                key="permission"
                initial={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.98 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{
                  opacity: 0,
                  scale: prefersReducedMotion ? 1 : 0.98,
                  transition: {
                    duration: prefersReducedMotion ? 0.12 : 0.2,
                    ease: 'easeInOut',
                  },
                }}
                transition={{
                  duration: prefersReducedMotion ? 0.12 : 0.2,
                  delay: prefersReducedMotion ? 0.12 : 0.2,
                  ease: 'easeInOut',
                }}
                className="mx-auto mb-2 w-full max-w-[700px]"
              >
                <ToolPermissionCard
                  permission={animationDemoPermission}
                  onDecision={async (_callId, approved) =>
                    setPermissionStage(approved ? 'authorized' : 'declined')
                  }
                />
              </motion.div>
            ) : permissionStage === 'authorized' || permissionStage === 'declined' ? (
              <motion.div
                key={permissionStage}
                initial={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.98 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.98 }}
                transition={{
                  duration: prefersReducedMotion ? 0.12 : 0.2,
                  ease: 'easeInOut',
                }}
                className="mx-auto mb-4 w-fit"
              >
                <VestryDecisionPill outcome={permissionStage} />
              </motion.div>
            ) : null}
          </AnimatePresence>
          <ChatInput
            input={input}
            setInput={setInput}
            mentions={mentions}
            setMentions={setMentions}
            isProcessing
            handleSend={() => undefined}
            onStopGeneration={() => undefined}
            model={model}
            onModelChange={setModel}
            agentActivityState={
              (permissionStage === 'agent' || permissionStage === 'dismissed') &&
              !isAgentActivityResumeDelayed
                ? agentActivityState
                : null
            }
          />
        </div>
      </div>
    </div>
  )
}

export const ExampleWorkingChain: Story = {
  args: {
    steps: [],
    startTime: 0,
    isComplete: false,
  },
  render: () => <ExampleWorkingChainPreview />,
}
