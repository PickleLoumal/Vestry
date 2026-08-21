import type { Automation, AutomationRun } from '@/features/automations/types'
import type { QuantOverviewPeriodResponse } from '@/shared/api/generated/model/quantOverviewPeriodResponse'
import type { Meta, StoryObj } from '@storybook/react-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { OverviewAutomationPreviewView } from './OverviewAutomationPreview'
import { OverviewKpiRow } from './OverviewKpiRow'

const storybookQueryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false },
  },
})

const overviewPeriod: QuantOverviewPeriodResponse = {
  start_date: '2026-04-30',
  end_date: '2026-07-30',
  previous_start_date: '2026-01-29',
  previous_end_date: '2026-04-29',
  reporting_currency: 'HKD',
  position_granularity: 'month',
  flow_granularity: 'month',
  positions: [],
  flows: [],
  net_worth: {
    current: 1_286_400,
    baseline: 1_248_000,
    absolute_change: 38_400,
    percentage_change: 3.08,
    percentage_state: 'available',
    percentage_unavailable_reason: null,
    basis: 'range_start',
  },
  liquid_assets: {
    current: 420_000,
    baseline: 380_000,
    absolute_change: 40_000,
    percentage_change: 10.53,
    percentage_state: 'available',
    percentage_unavailable_reason: null,
    basis: 'range_start',
  },
  income: {
    current: 58_420,
    baseline: 52_000,
    absolute_change: 6420,
    percentage_change: 12.35,
    percentage_state: 'available',
    percentage_unavailable_reason: null,
    basis: 'prior_period',
  },
  expense: {
    current: 40_020,
    baseline: 43_000,
    absolute_change: -2980,
    percentage_change: -6.93,
    percentage_state: 'available',
    percentage_unavailable_reason: null,
    basis: 'prior_period',
  },
}

const briefingKpiRow = (
  <OverviewKpiRow period={overviewPeriod} isLoading={false} reportingCurrency="HKD" />
)

const automation: Automation = {
  id: 'automation-1',
  user_id: 'user-1',
  name: 'Morning financial brief',
  instruction: 'Review my financial position and tell me what needs attention.',
  meta: {
    avatar: {
      variant: 'marble',
      seed: 'maya-chen-cash-flow',
      colors: ['#111827', '#312E81', '#7C3AED', '#F472B6'],
    },
  },
  status: 'active',
  triggers: {
    version: 1,
    root: {
      kind: 'schedule',
      schedule: { kind: 'cron', expression: '0 8 * * 1-5', timezone: 'Asia/Hong_Kong' },
    },
  },
  trigger_summary: 'Weekdays at 8:00 AM',
  execution_config: {
    provider: 'google',
    model: 'gemini-2.5-pro',
    options: {},
    web_search: false,
    skill_ids: [],
    enabled_tool_names: [],
  },
  grants: [],
  version: 1,
  next_run_at: '2026-07-28T00:00:00Z',
  consecutive_failures: 0,
  pause_reason: null,
  created_at: '2026-07-20T00:00:00Z',
  updated_at: '2026-07-27T00:00:00Z',
}

const run: AutomationRun = {
  id: 'run-1',
  automation_id: automation.id,
  user_id: 'user-1',
  trigger: 'scheduled',
  status: 'succeeded',
  scheduled_for: '2026-07-27T00:00:00Z',
  reviewed_at: null,
  error: null,
  attempts: [
    {
      id: 'attempt-1',
      run_id: 'run-1',
      attempt_no: 1,
      chat_run_id: 'chat-run-1',
      session_id: 'session-1',
      status: 'succeeded',
      error: null,
      memory_status: 'appended',
      memory_error: null,
      memory_entry_at: '2026-07-27T00:01:00Z',
      started_at: '2026-07-27T00:00:00Z',
      completed_at: '2026-07-27T00:01:00Z',
      created_at: '2026-07-27T00:00:00Z',
      updated_at: '2026-07-27T00:01:00Z',
    },
  ],
  attempt_count: 1,
  coalesced_count: 1,
  trigger_evidence_snapshot: [
    {
      source: 'calc',
      kind: 'derived',
      label: 'Monthly surplus',
      display_value: 'HKD 18,400',
      locator: 'cashflow.monthly_surplus',
    },
    {
      source: 'ledger',
      kind: 'metric',
      label: 'Card payment',
      display_value: 'HKD 12,800 due Aug 2',
      locator: 'credit_card.upcoming_payment',
    },
    {
      source: 'quant',
      kind: 'metric',
      label: 'Resilience',
      display_value: '8.6 months',
      locator: 'quant.survival_runway',
    },
  ],
  contributing_event_ids: [],
  result: {
    schema_version: 2,
    title: 'Weekly cash-flow outlook',
    summary: 'Cash flow remains comfortably positive.',
    full_text: '# Weekly cash-flow outlook\n\nCash flow remains comfortably positive.',
    document_id: 'document-1',
    document_digest: 'a'.repeat(64),
    publication_availability: 'available',
    publication_verification_status: 'passed',
    source: 'verified_answer_output',
  },
  created_at: '2026-07-27T00:00:00Z',
  updated_at: '2026-07-27T00:01:00Z',
}

const spendingAutomation: Automation = {
  ...automation,
  id: 'automation-2',
  name: 'Weekly spending review',
  instruction: 'One HKD 786 charge at Apple needs a category before the weekly close.',
  meta: {
    avatar: {
      variant: 'marble',
      seed: 'theo-malik-spending',
      colors: ['#0F172A', '#075985', '#38BDF8', '#E0F2FE'],
    },
  },
  trigger_summary: 'Mondays at 8:15 AM',
  execution_config: {
    ...automation.execution_config,
    skill_ids: ['category-review', 'merchant-research'],
    enabled_tool_names: ['list_ledger_transactions'],
  },
}

const wealthAutomation: Automation = {
  ...automation,
  id: 'automation-3',
  name: 'Monthly wealth check',
  instruction: 'Your cash buffer is 0.6 months above target.',
  meta: {
    avatar: {
      variant: 'marble',
      seed: 'lina-park-wealth',
      colors: ['#1C1917', '#7F1D1D', '#FB7185', '#FDE68A'],
    },
  },
  trigger_summary: 'First day of each month',
  execution_config: {
    ...automation.execution_config,
    skill_ids: ['financial-modeling', 'goal-review'],
    enabled_tool_names: ['get_net_worth'],
  },
}

const subscriptionAutomation: Automation = {
  ...automation,
  id: 'automation-4',
  name: 'Renewal watch',
  instruction: 'Three renewals are due this week.',
  meta: {
    avatar: {
      variant: 'marble',
      seed: 'arun-mehta-renewals',
      colors: ['#052E16', '#115E59', '#5EEAD4', '#FEF3C7'],
    },
  },
  trigger_summary: 'Daily at 7:45 AM',
  execution_config: {
    ...automation.execution_config,
    skill_ids: ['subscription-review', 'price-monitoring'],
    enabled_tool_names: ['list_subscriptions'],
  },
}

const expertAutomations = [automation, spendingAutomation, wealthAutomation, subscriptionAutomation]

const expertRuns = expertAutomations.map(
  (item, index): AutomationRun => ({
    ...run,
    id: `run-${index + 1}`,
    automation_id: item.id,
    reviewed_at: index === 1 ? null : run.reviewed_at,
    status: index === 1 ? 'needs_approval' : 'succeeded',
    attempts: run.attempts.map((attempt) => ({
      ...attempt,
      id: `attempt-${index + 1}`,
      run_id: `run-${index + 1}`,
      session_id: `session-${index + 1}`,
    })),
  })
)

const meta = {
  title: 'Quant/Overview Automation Preview',
  component: OverviewAutomationPreviewView,
  decorators: [
    (Story) => (
      <QueryClientProvider client={storybookQueryClient}>
        <MemoryRouter>
          <div className="min-h-screen bg-white p-6">
            <div className="mx-auto max-w-[1600px]">
              <Story />
            </div>
          </div>
        </MemoryRouter>
      </QueryClientProvider>
    ),
  ],
  parameters: { layout: 'fullscreen' },
} satisfies Meta<typeof OverviewAutomationPreviewView>

export default meta
type Story = StoryObj<typeof meta>

export const LatestRun: Story = {
  args: {
    automations: expertAutomations,
    automation,
    run,
    skills: [
      {
        id: 'financial-modeling',
        display_name: 'Financial modeling',
        description: '',
        allowed_tools: [],
      },
      {
        id: 'goal-review',
        display_name: 'Goal review',
        description: '',
        allowed_tools: [],
      },
      {
        id: 'category-review',
        display_name: 'Categorisation',
        description: '',
        allowed_tools: [],
      },
      {
        id: 'merchant-research',
        display_name: 'Merchant research',
        description: '',
        allowed_tools: [],
      },
      {
        id: 'subscription-review',
        display_name: 'Renewal review',
        description: '',
        allowed_tools: [],
      },
      {
        id: 'price-monitoring',
        display_name: 'Price monitoring',
        description: '',
        allowed_tools: [],
      },
    ],
    experts: expertAutomations.map((item, index) => ({
      automation: item,
      run: expertRuns[index],
      preview: {
        schema_version: 2,
        title: item.name,
        summary: item.instruction,
        full_text: item.instruction,
        document_id: `document-${index + 1}`,
        document_digest: 'a'.repeat(64),
        publication_availability: 'available',
        publication_verification_status: 'passed',
        source: 'verified_answer_output',
      },
    })),
    preview: {
      schema_version: 2,
      title: 'Weekly cash-flow outlook',
      summary:
        'Cash flow remains comfortably positive. Reserve the upcoming HKD 12,800 card payment first; the remaining surplus can move toward your emergency-fund target without tightening day-to-day spending.',
      full_text:
        'Cash flow remains comfortably positive. Reserve the upcoming HKD 12,800 card payment first; the remaining surplus can move toward your emergency-fund target without tightening day-to-day spending.',
      document_id: 'document-1',
      document_digest: 'a'.repeat(64),
      publication_availability: 'available',
      publication_verification_status: 'passed',
      source: 'verified_answer_output',
    },
    kpiRow: briefingKpiRow,
  },
}

export const NeedsApproval: Story = {
  args: {
    automations: [automation],
    automation,
    run: { ...run, status: 'needs_approval' },
    preview: null,
    kpiRow: briefingKpiRow,
  },
}
