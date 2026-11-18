import { toastIcons } from '@/components/ui/toast-icons'
import { GoalMetricTooltip } from '@/components/goals/GoalMetricChart'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { Goal, GoalMetricSeries } from '@/components/goals/api'
import GoalsPage, { buildMetricSeries, GoalCreatePage, GoalDetailPage } from './index'

const apiMocks = vi.hoisted(() => ({
  useGoal: vi.fn(),
  useBindGoalFunding: vi.fn(),
  useCreateGoal: vi.fn(),
  useGoalFactorCatalog: vi.fn(),
  useGoals: vi.fn(),
  useGoalMetricSeries: vi.fn(),
  usePreviewGoalFundingBinding: vi.fn(),
  useReviseGoalDefinition: vi.fn(),
  useTransitionGoalLifecycle: vi.fn(),
  useGoalFundingHistory: vi.fn(),
  useTransactionAccounts: vi.fn(),
}))
const toastMocks = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
vi.mock('sonner', () => ({ toast: toastMocks }))
vi.mock('@/components/goals/api', () => ({
  useGoal: apiMocks.useGoal,
  useBindGoalFunding: apiMocks.useBindGoalFunding,
  useCreateGoal: apiMocks.useCreateGoal,
  useGoalFactorCatalog: apiMocks.useGoalFactorCatalog,
  useGoals: apiMocks.useGoals,
  useGoalMetricSeries: apiMocks.useGoalMetricSeries,
  usePreviewGoalFundingBinding: apiMocks.usePreviewGoalFundingBinding,
  useReviseGoalDefinition: apiMocks.useReviseGoalDefinition,
  useTransitionGoalLifecycle: apiMocks.useTransitionGoalLifecycle,
  useGoalFundingHistory: apiMocks.useGoalFundingHistory,
  useSetGoalFundingBalanceInclusion: () => ({ mutate: vi.fn(), isPending: false, error: null }),
}))
vi.mock('@/components/transactions/api', () => ({
  useTransactionAccounts: apiMocks.useTransactionAccounts,
}))
vi.mock('@/components/goals/GoalFundingActions', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/components/goals/GoalFundingActions')>()
  return {
    ...actual,
    GoalFundingActions: ({
      onChangeBinding,
      onRemoveBinding,
    }: {
      onChangeBinding?: () => void
      onRemoveBinding?: () => void
    }) => (
      <>
        <button type="button">Deposit</button>
        <button type="button">Withdraw</button>
        {onChangeBinding ? (
          <button type="button" onClick={onChangeBinding}>
            Change binding
          </button>
        ) : null}
        {onRemoveBinding ? (
          <button type="button" onClick={onRemoveBinding}>
            Remove binding
          </button>
        ) : null}
      </>
    ),
  }
})
vi.mock('@/components/goals/GoalFundingBindingDialog', () => ({
  GoalFundingBindingDialog: () => null,
}))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD', isLoading: false, isError: false }),
}))
vi.mock('@/components/transactions/TransactionDateRangeDialog', () => ({
  TransactionDateRangeDialog: () => null,
}))
vi.mock('@/components/transactions/PeriodSelector', () => ({
  PeriodSelector: ({ onChange }: { onChange: (period: string) => void }) => (
    <button type="button" aria-label="Goal analytics period" onClick={() => onChange('6m')}>
      Period
    </button>
  ),
}))
vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: ({
    breadcrumbs,
    actions,
  }: {
    breadcrumbs: Array<{ label: string }>
    actions?: React.ReactNode
  }) => (
    <header>
      {breadcrumbs.map((item) => item.label).join(' / ')}
      {actions}
    </header>
  ),
}))
vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  LineChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  CartesianGrid: () => null,
  XAxis: () => null,
  YAxis: ({
    domain,
    hide,
    niceTicks,
    tickCount,
    tickFormatter,
    width,
  }: {
    domain?: [string, string]
    hide?: boolean
    niceTicks?: string
    tickCount?: number
    tickFormatter?: (value: number) => string
    width?: number | 'auto'
  }) =>
    hide ? null : (
      <span
        data-y-axis
        data-domain={domain?.join(',')}
        data-nice-ticks={niceTicks}
        data-tick-count={tickCount}
        data-tick-fifteen={tickFormatter?.(15)}
        data-tick-one-hundred-ten-thousand={tickFormatter?.(110000)}
        data-width={width}
      />
    ),
  Tooltip: ({
    animationDuration,
    cursor,
    isAnimationActive,
    offset,
  }: {
    animationDuration: number
    cursor: { stroke: string; strokeWidth: number }
    isAnimationActive: boolean
    offset: number
  }) => (
    <span
      data-chart-tooltip
      data-animation-duration={animationDuration}
      data-animation-active={isAnimationActive}
      data-cursor-stroke={cursor.stroke}
      data-cursor-stroke-width={cursor.strokeWidth}
      data-offset={offset}
    />
  ),
  ReferenceLine: ({
    label,
    y,
  }: {
    label?: { value?: string }
    y: number
  }) => <span data-baseline={y} data-baseline-label={label?.value} />,
  Line: ({
    activeDot,
    dataKey,
    isAnimationActive,
    stroke,
    type,
  }: {
    activeDot: { r: number; fill: string; stroke: string; strokeWidth: number }
    dataKey: string
    isAnimationActive: boolean
    stroke: string
    type: string
  }) => (
    <span
      data-line={dataKey}
      data-curve={type}
      data-animation-active={isAnimationActive}
      data-stroke={stroke}
      data-active-dot-radius={activeDot.r}
      data-active-dot-fill={activeDot.fill}
      data-active-dot-stroke={activeDot.stroke}
      data-active-dot-stroke-width={activeDot.strokeWidth}
    />
  ),
}))

const factor = {
  id: 'factor-savings',
  identity_key: 'savings-rate',
  metric_key: 'savings_rate',
  label: 'Savings rate',
  unit: 'percent',
  scope: { type: 'ledger' as const },
  window: { kind: 'trailing_months' as const, months: 3 },
  enabled: true,
  presentation_role: 'primary' as const,
  health_effect: 'required' as const,
  direction: 'at_least' as const,
  healthy_boundary: '20.000000',
  critical_boundary: '0.000000',
  position: 0,
}

const goal = {
  id: 'goal-one',
  lifecycle_state: 'active',
  allowed_lifecycle_targets: ['paused'],
  definition: {
    id: 'revision-one',
    revision_number: 1,
    title: 'Savings resilience',
    purpose: 'Maintain a durable savings rate.',
    priority: 'high',
    effective_from: '2026-06-01',
    factors: [factor],
    funding_plan: null,
    metadata: {},
    recorded_at: '2026-06-01T00:00:00Z',
  },
  assessment: {
    health: 'healthy',
    factors: [
      {
        factor_rule_id: factor.id,
        health: 'healthy',
        observation: {
          availability: 'available',
          canonical_value: '23.456',
          scope_payload: { reporting_currency: 'HKD' },
        },
      },
    ],
  },
  funding: null,
  created_at: '2026-06-01T00:00:00Z',
  updated_at: '2026-08-09T00:00:00Z',
} as unknown as Goal

const series = {
  goal_id: goal.id,
  series: [
    {
      factor_rule_id: factor.id,
      metric_key: factor.metric_key,
      label: factor.label,
      unit: factor.unit,
      points: [
        {
          period_end: '2026-07-31',
          observation: { availability: 'available', canonical_value: '18.5' },
        },
        {
          period_end: '2026-08-09',
          observation: { availability: 'available', canonical_value: '23.456' },
        },
      ],
    },
  ],
} as unknown as GoalMetricSeries

describe('Goals library', () => {
  beforeEach(() => {
    apiMocks.useTransactionAccounts.mockReturnValue({
      data: { source_accounts: [], destination_accounts: [] },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    })
    toastMocks.success.mockReset()
    toastMocks.error.mockReset()
    apiMocks.useBindGoalFunding.mockReturnValue({
      isPending: false,
      mutateAsync: vi.fn(),
    })
    apiMocks.useCreateGoal.mockReturnValue({
      isPending: false,
      mutateAsync: vi.fn(),
    })
    apiMocks.useGoalFundingHistory.mockReturnValue({
      data: { movements: [], availability: 'available' },
      isLoading: false,
      error: null,
    })
    apiMocks.useGoals.mockReturnValue({
      data: { goals: [goal], as_of: '2026-08-09' },
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    })
    apiMocks.useGoal.mockReturnValue({
      data: goal,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    })
    apiMocks.useGoalMetricSeries.mockReturnValue({ data: series, isLoading: false })
    apiMocks.usePreviewGoalFundingBinding.mockReturnValue({
      isPending: false,
      mutateAsync: vi.fn(),
    })
    apiMocks.useGoalFactorCatalog.mockReturnValue({
      data: {
        catalog_version: 'factor-catalog@2',
        factors: [
          {
            key: factor.metric_key,
            label: factor.label,
            unit_kind: 'percent',
            measure: 'savings_rate_percent',
            aggregation: 'ratio_of_average_monthly_flows',
            direction: 'at_least',
            supported_scopes: ['ledger'],
            supported_windows: ['calendar_month', 'trailing_months'],
            historical_resolver: 'ledger_cashflow',
            partial_period_policy: 'current_month_actual',
            evaluator_version: 'goal-assessment@2',
            description: 'Net cash flow divided by income.',
          },
          {
            key: 'net_worth',
            label: 'Net worth',
            unit_kind: 'reporting_currency',
            measure: 'net_worth_amount',
            aggregation: 'closing_position',
            direction: 'at_least',
            supported_scopes: ['ledger'],
            supported_windows: ['current_position'],
            historical_resolver: 'ledger_position',
            partial_period_policy: 'as_of_position',
            evaluator_version: 'goal-assessment@2',
            description: 'Actual ledger net worth.',
          },
        ],
      },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    })
    apiMocks.useReviseGoalDefinition.mockReturnValue({
      isPending: false,
      mutateAsync: vi.fn().mockResolvedValue({ goal }),
    })
    apiMocks.useTransitionGoalLifecycle.mockReturnValue({
      isPending: false,
      mutateAsync: vi.fn(),
    })
  })

  it('uses a Sites-style library and keeps goal details off the main page', () => {
    const archivedGoal = {
      ...goal,
      id: 'goal-archived',
      lifecycle_state: 'archived',
      definition: { ...goal.definition, title: 'Archived resilience' },
    } as Goal
    apiMocks.useGoals.mockReturnValue({
      data: { goals: [goal, archivedGoal], as_of: '2026-08-09' },
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    })
    render(
      <MemoryRouter>
        <GoalsPage />
      </MemoryRouter>
    )

    expect(screen.getByRole('heading', { level: 1, name: 'Goals' })).toHaveClass('sr-only')
    expect(
      screen.queryByText('Turn your intentions into measurable outcomes')
    ).not.toBeInTheDocument()
    const filterGroup = screen.getByRole('group', { name: 'Filter goals' })
    const search = screen.getByRole('searchbox', { name: 'Search goals' })
    expect(filterGroup.compareDocumentPosition(search)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(screen.getByRole('button', { name: 'All 2' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Active 1' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Paused 0' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Archived 1' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open Savings resilience' })).toHaveAttribute(
      'href',
      '/goals/goal-one'
    )
    const goalRow = screen.getByRole('link', { name: 'Open Savings resilience' })
    expect(goalRow).toHaveClass('grid-cols-subgrid')
    expect(goalRow.children).toHaveLength(3)
    expect(goalRow.children[0]).toHaveTextContent('Savings resilience')
    expect(goalRow.children[1]).toHaveTextContent('Aug 9')
    expect(within(goalRow).queryByText(/^Goal$/)).not.toBeInTheDocument()
    expect(screen.queryByText('Open')).not.toBeInTheDocument()
    expect(within(goalRow).queryByText(/^active$/i)).not.toBeInTheDocument()
    expect(within(goalRow).getByLabelText('On track')).toHaveAttribute(
      'data-health-state',
      'onTrack'
    )
    expect(screen.queryByRole('img', { name: 'Savings rate trend' })).not.toBeInTheDocument()
    expect(screen.queryByText('Savings rate')).not.toBeInTheDocument()
    expect(screen.queryByText('23.46%')).not.toBeInTheDocument()
    expect(screen.queryByText('Healthy')).not.toBeInTheDocument()
    expect(screen.queryByText('Maintain a durable savings rate.')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Archived 1' }))
    expect(screen.queryByRole('link', { name: 'Open Savings resilience' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open Archived resilience' })).toBeInTheDocument()
  })

  it('defaults the effective date to the profile day after Hong Kong midnight', () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-10-21T17:00:00Z'))
    try {
      render(<MemoryRouter><GoalCreatePage /></MemoryRouter>)
      expect(screen.getByRole('button', { name: 'Goal effective date' })).toHaveTextContent('10/22/2026')
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps Confirm clickable and highlights missing fields until they are corrected', async () => {
    render(
      <MemoryRouter>
        <GoalCreatePage />
      </MemoryRouter>
    )
    const confirm = screen.getByRole('button', { name: 'Confirm' })
    const name = screen.getByRole('textbox', { name: 'Goal name' })
    const metrics = screen.getByRole('combobox', { name: 'Goal metrics' })
    expect(confirm).toBeEnabled()
    expect(name).not.toHaveAttribute('aria-invalid', 'true')
    fireEvent.click(confirm)
    expect(name).toHaveAttribute('aria-invalid', 'true')
    expect(metrics).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('textbox', { name: 'Goal purpose' })).not.toHaveAttribute(
      'aria-invalid',
      'true'
    )
    expect(apiMocks.useCreateGoal().mutateAsync).not.toHaveBeenCalled()
    await waitFor(() => expect(name).toHaveFocus())

    fireEvent.change(name, { target: { value: 'Emergency reserve' } })
    expect(name).not.toHaveAttribute('aria-invalid', 'true')
    expect(metrics).toHaveAttribute('aria-invalid', 'true')
    fireEvent.click(confirm)
    await waitFor(() => expect(metrics).toHaveFocus())
    fireEvent.click(screen.getByRole('button', { name: 'Add funding' }))
    expect(metrics).not.toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('textbox', { name: 'Funding target amount' })).not.toHaveAttribute(
      'aria-invalid',
      'true'
    )
    expect(confirm).toBeEnabled()
  })

  it('marks missing metric boundaries and invalid ordering without submitting', async () => {
    render(
      <MemoryRouter>
        <GoalCreatePage />
      </MemoryRouter>
    )
    fireEvent.change(screen.getByRole('textbox', { name: 'Goal name' }), {
      target: { value: 'Net worth goal' },
    })
    fireEvent.click(screen.getByRole('combobox', { name: 'Goal metrics' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Net worth' }))
    const healthy = screen.getByRole('textbox', { name: 'Net worth healthy boundary' })
    const critical = screen.getByRole('textbox', { name: 'Net worth critical boundary' })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    expect(healthy).toHaveAttribute('aria-invalid', 'true')
    expect(critical).toHaveAttribute('aria-invalid', 'true')
    await waitFor(() => expect(healthy).toHaveFocus())
    fireEvent.change(healthy, { target: { value: '10000' } })
    expect(healthy).not.toHaveAttribute('aria-invalid', 'true')
    expect(critical).toHaveAttribute('aria-invalid', 'true')
    fireEvent.change(critical, { target: { value: '20000' } })
    expect(healthy).toHaveAttribute('aria-invalid', 'true')
    expect(critical).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('alert')).toHaveTextContent('critical must be below healthy')
    fireEvent.change(critical, { target: { value: '200' } })
    expect(healthy).not.toHaveAttribute('aria-invalid', 'true')
    expect(critical).not.toHaveAttribute('aria-invalid', 'true')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(apiMocks.useCreateGoal().mutateAsync).not.toHaveBeenCalled()
  })

  it('marks a missing funding account and an invalid optional funding target', async () => {
    render(
      <MemoryRouter>
        <GoalCreatePage />
      </MemoryRouter>
    )
    fireEvent.change(screen.getByRole('textbox', { name: 'Goal name' }), {
      target: { value: 'Reserve' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add funding' }))
    const target = screen.getByRole('textbox', { name: 'Funding target amount' })
    fireEvent.change(target, { target: { value: '-10' } })
    fireEvent.click(screen.getByRole('combobox', { name: 'Funding account type' }))
    fireEvent.click(await screen.findByRole('option', { name: 'Existing account' }))
    const account = screen.getByRole('combobox', { name: 'Funding account' })
    const confirm = screen.getByRole('button', { name: 'Confirm' })
    expect(confirm).toBeEnabled()
    fireEvent.click(confirm)
    expect(target).toHaveAttribute('aria-invalid', 'true')
    expect(account).toHaveAttribute('aria-invalid', 'true')
    fireEvent.change(target, { target: { value: '' } })
    expect(target).not.toHaveAttribute('aria-invalid', 'true')
    expect(account).toHaveAttribute('aria-invalid', 'true')
    expect(apiMocks.useCreateGoal().mutateAsync).not.toHaveBeenCalled()
  })

  it('keeps Confirm disabled while saving and ignores duplicate form submissions', () => {
    const create = vi.fn()
    apiMocks.useCreateGoal.mockReturnValue({ isPending: true, mutateAsync: create })
    render(
      <MemoryRouter>
        <GoalCreatePage />
      </MemoryRouter>
    )
    expect(screen.getByRole('button', { name: 'Confirm' })).toBeDisabled()
    fireEvent.submit(screen.getByRole('form', { name: 'Create goal' }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(create).not.toHaveBeenCalled()
  })

  it('creates a funding-only goal without requiring an optional target or purpose', async () => {
    const create = vi.fn().mockResolvedValue({ goal })
    const bind = vi.fn().mockResolvedValue({ goal })
    apiMocks.useCreateGoal.mockReturnValue({ isPending: false, mutateAsync: create })
    apiMocks.usePreviewGoalFundingBinding.mockReturnValue({
      isPending: false,
      mutateAsync: vi.fn().mockResolvedValue({
        can_execute: true,
        funding_mode: 'virtual',
        expected_state: { lifecycle_state: 'active', definition_revision: 1 },
      }),
    })
    apiMocks.useBindGoalFunding.mockReturnValue({ isPending: false, mutateAsync: bind })
    render(
      <MemoryRouter>
        <GoalCreatePage />
      </MemoryRouter>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Goal name' }), {
      target: { value: 'Emergency reserve' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add funding' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    await waitFor(() => expect(bind).toHaveBeenCalledOnce())
    expect(create).toHaveBeenCalledWith(
      expect.objectContaining({
        definition: expect.objectContaining({
          title: 'Emergency reserve',
          purpose: null,
          factors: [],
          funding_plan: { currency: 'HKD', target_amount: null },
        }),
      })
    )
  })

  it.each([
    { isLoading: true, isError: false },
    { isLoading: false, isError: true },
  ])('does not submit while funding accounts are unavailable (%j)', async (status) => {
    apiMocks.useTransactionAccounts.mockReturnValue({ ...status, refetch: vi.fn() })
    render(
      <MemoryRouter>
        <GoalCreatePage />
      </MemoryRouter>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Add funding' }))
    fireEvent.click(screen.getByRole('combobox', { name: 'Funding account type' }))
    fireEvent.click(await screen.findByRole('option', { name: 'Existing account' }))
    expect(screen.getByRole('button', { name: 'Confirm' })).toBeDisabled()
    fireEvent.submit(screen.getByRole('form', { name: 'Create goal' }))
    expect(apiMocks.useCreateGoal().mutateAsync).not.toHaveBeenCalled()
  })

  it('creates a Goal through the shared page-level settings form', async () => {
    const create = vi.fn().mockResolvedValue({ goal })
    const previewFunding = vi.fn().mockResolvedValue({
      can_execute: true,
      blockers: [],
      funding_mode: 'virtual',
      selected_account_id: null,
      expected_state: { lifecycle_state: 'active', definition_revision: 1 },
    })
    const bindFunding = vi.fn().mockResolvedValue({ goal })
    apiMocks.useCreateGoal.mockReturnValue({ isPending: false, mutateAsync: create })
    apiMocks.usePreviewGoalFundingBinding.mockReturnValue({
      isPending: false,
      mutateAsync: previewFunding,
    })
    apiMocks.useBindGoalFunding.mockReturnValue({ isPending: false, mutateAsync: bindFunding })

    render(
      <MemoryRouter initialEntries={['/goals']}>
        <Routes>
          <Route path="/goals" element={<GoalsPage />} />
          <Route path="/goals/new" element={<GoalCreatePage />} />
          <Route path="/goals/:goalId" element={<div data-testid="created-goal" />} />
        </Routes>
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'New goal' }))

    expect(screen.getByRole('main', { name: 'New goal' })).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'General' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Metrics' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Danger zone' })).not.toBeInTheDocument()

    fireEvent.change(screen.getByRole('textbox', { name: 'Goal name' }), {
      target: { value: 'Emergency reserve' },
    })
    fireEvent.change(screen.getByRole('textbox', { name: 'Goal purpose' }), {
      target: { value: 'Protect six months of essential spending.' },
    })
    fireEvent.click(screen.getByRole('combobox', { name: 'Goal metrics' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Net worth' }))
    const healthyBoundary = screen.getByRole('textbox', { name: 'Net worth healthy boundary' })
    fireEvent.change(healthyBoundary, {
      target: { value: '20000' },
    })
    expect(healthyBoundary).toHaveValue('20,000')
    fireEvent.change(screen.getByRole('textbox', { name: 'Net worth critical boundary' }), {
      target: { value: '5000' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add funding' }))
    const fundingTarget = screen.getByRole('textbox', { name: 'Funding target amount' })
    fireEvent.change(fundingTarget, { target: { value: '150000' } })
    expect(fundingTarget).toHaveValue('150,000')
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))

    await waitFor(() => expect(create).toHaveBeenCalledOnce())
    expect(create.mock.calls[0][0]).toEqual({
      idempotency_key: expect.any(String),
      definition: {
        title: 'Emergency reserve',
        purpose: 'Protect six months of essential spending.',
        priority: 'none',
        effective_from: expect.any(String),
        factors: [
          expect.objectContaining({
            metric_key: 'net_worth',
            presentation_role: 'primary',
            healthy_boundary: '20000',
            critical_boundary: '5000',
          }),
        ],
        funding_plan: { currency: 'HKD', target_amount: '150000' },
      },
    })
    expect(previewFunding).toHaveBeenCalledWith({
      goal_id: goal.id,
      request: {
        action: 'bind',
        funding_mode: 'virtual',
        include_account_balance: false,
      },
    })
    expect(bindFunding).toHaveBeenCalledWith({
      goal_id: goal.id,
      binding: {
        idempotency_key: expect.any(String),
        expected_state: { lifecycle_state: 'active', definition_revision: 1 },
        funding_mode: 'virtual',
        include_account_balance: false,
      },
    })
    expect(await screen.findByTestId('created-goal')).toBeInTheDocument()
  })

  it('renders one independent goal page with a Codex analytics-style metric chart', async () => {
    const transition = vi.fn().mockResolvedValue({ goal: { ...goal, lifecycle_state: 'paused' } })
    apiMocks.useTransitionGoalLifecycle.mockReturnValue({
      isPending: false,
      mutateAsync: transition,
    })
    const netWorthFactor = {
      ...factor,
      id: 'factor-net-worth',
      identity_key: 'net-worth',
      metric_key: 'net_worth',
      label: 'Net worth',
      unit: 'HKD',
      window: { kind: 'current_position' as const },
      presentation_role: 'supporting' as const,
      healthy_boundary: '100000',
      critical_boundary: '50000',
      position: 1,
    }
    apiMocks.useGoal.mockReturnValue({
      data: {
        ...goal,
        definition: { ...goal.definition, factors: [factor, netWorthFactor] },
        assessment: {
          ...goal.assessment,
          factors: [
            ...(goal.assessment?.factors ?? []),
            {
              factor_rule_id: netWorthFactor.id,
              health: 'at_risk',
              observation: { availability: 'available', canonical_value: '71980.76' },
            },
          ],
        },
      } as Goal,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    })
    apiMocks.useGoalMetricSeries.mockReturnValue({
      data: {
        ...series,
        series: [
          ...series.series,
          {
            factor_rule_id: netWorthFactor.id,
            metric_key: netWorthFactor.metric_key,
            label: netWorthFactor.label,
            unit: netWorthFactor.unit,
            points: [
              {
                period_end: '2026-08-09',
                observation: { availability: 'available', canonical_value: '71980.76' },
              },
            ],
          },
        ],
      } as GoalMetricSeries,
      isLoading: false,
      isFetching: true,
    })
    render(
      <MemoryRouter initialEntries={['/goals/goal-one']}>
        <Routes>
          <Route path="/goals/:goalId" element={<GoalDetailPage />} />
        </Routes>
      </MemoryRouter>
    )

    expect(screen.getByRole('main', { name: 'Goal detail' })).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Goal lifecycle' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Pause goal' }))
    await waitFor(() =>
      expect(transition).toHaveBeenCalledWith(
        expect.objectContaining({ goal_id: goal.id, to_state: 'paused' })
      )
    )
    expect(toastMocks.success).toHaveBeenCalledWith('Goal paused', { icon: toastIcons.pause })
    expect(screen.getByRole('textbox', { name: 'Goal purpose' })).toHaveValue(
      'Maintain a durable savings rate.'
    )
    expect(screen.getByRole('tab', { name: 'Analytics' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getAllByText('23.46%')).toHaveLength(2)
    const analyticsChart = screen.getByRole('figure', { name: 'Savings rate over time chart' })
    expect(analyticsChart).toHaveClass('h-72')
    expect(analyticsChart.closest('section')).toHaveClass('rounded-[16px]')
    const metricTable = screen.getByText('Metric').closest('table')
    expect(metricTable?.parentElement).toHaveClass(
      'overflow-x-auto',
      'rounded-2xl',
      'border',
      'border-border/80',
      'bg-background'
    )
    expect(metricTable?.parentElement).not.toHaveClass('p-4')
    expect(screen.getByRole('status')).toHaveTextContent('Updating')
    const line = document.querySelector('[data-line="value"]')
    expect(line).toHaveAttribute('data-curve', 'monotone')
    expect(line).toHaveAttribute('data-animation-active', 'false')
    expect(line).toHaveAttribute('data-active-dot-radius', '4')
    expect(line).toHaveAttribute('data-active-dot-fill', '#2e9bf4')
    expect(line).toHaveAttribute('data-active-dot-stroke', 'var(--background)')
    expect(line).toHaveAttribute('data-active-dot-stroke-width', '2')
    expect(line).toHaveAttribute('data-stroke', '#2e9bf4')
    const tooltip = document.querySelector('[data-chart-tooltip]')
    expect(tooltip).toHaveAttribute('data-animation-duration', '0')
    expect(tooltip).toHaveAttribute('data-animation-active', 'false')
    expect(tooltip).toHaveAttribute('data-cursor-stroke', 'var(--border)')
    expect(tooltip).toHaveAttribute('data-cursor-stroke-width', '1')
    expect(tooltip).toHaveAttribute('data-offset', '6')
    expect(document.querySelector('[data-baseline="20"]')).toBeInTheDocument()
    expect(document.querySelector('[data-baseline="20"]')).toHaveAttribute(
      'data-baseline-label',
      'Baseline 20.00%'
    )
    const savingsAxis = document.querySelector('[data-y-axis]')
    expect(savingsAxis).toHaveAttribute('data-domain', 'auto,auto')
    expect(savingsAxis).toHaveAttribute('data-nice-ticks', 'snap125')
    expect(savingsAxis).toHaveAttribute('data-tick-count', '5')
    expect(savingsAxis).toHaveAttribute('data-tick-fifteen', '15.00%')
    expect(savingsAxis).toHaveAttribute('data-width', 'auto')
    expect(screen.getByText('Baseline')).toBeInTheDocument()
    expect(screen.queryByText('≥')).not.toBeInTheDocument()
    expect(screen.queryByText('≤')).not.toBeInTheDocument()
    expect(screen.getByText('Current value').nextElementSibling).toHaveClass('min-h-6', 'items-end')
    expect(screen.getByText('Health').nextElementSibling).toHaveClass('min-h-6', 'items-end')

    const currentValueCell = screen
      .getByRole('button', { name: 'Show Savings rate analytics from current value' })
      .closest('td')
    const baselineValueCell = screen
      .getByRole('button', { name: 'Show Savings rate analytics from baseline' })
      .closest('td')
    expect(currentValueCell).toHaveClass('text-foreground')
    expect(baselineValueCell).toHaveClass('text-foreground')
    expect(within(currentValueCell as HTMLElement).getByRole('button')).toHaveClass('py-2')
    expect(within(baselineValueCell as HTMLElement).getByRole('button')).toHaveClass('py-2')
    expect(screen.getByRole('button', { name: 'Show Savings rate analytics' })).toHaveClass('py-2')
    expect(
      screen.getByRole('button', { name: 'Show Savings rate analytics' }).closest('tr')
    ).toHaveClass('border-b', 'last:border-b-0')

    fireEvent.click(screen.getByRole('button', { name: 'Show Net worth analytics' }))
    expect(screen.getByRole('figure', { name: 'Net worth over time chart' })).toBeInTheDocument()
    expect(screen.getByText('At risk').closest('[data-health-state]')).toHaveAttribute(
      'data-health-state',
      'atRisk'
    )
    expect(document.querySelector('[data-baseline="100000"]')).toBeInTheDocument()
    expect(document.querySelector('[data-line="value"]')).toHaveAttribute('data-stroke', '#8b5cf6')
    expect(document.querySelector('[data-baseline="100000"]')).toHaveAttribute(
      'data-baseline-label',
      'Baseline 100,000.00 HKD'
    )
    const moneyAxis = document.querySelector('[data-y-axis]')
    expect(moneyAxis).toHaveAttribute('data-tick-one-hundred-ten-thousand', '110,000.00')
    expect(moneyAxis).toHaveAttribute('data-width', 'auto')
    expect(screen.getByRole('button', { name: 'Show Net worth analytics' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
  })

  it('keeps a multiline purpose editable while composing and saves it on Enter', () => {
    render(
      <MemoryRouter initialEntries={['/goals/goal-one']}>
        <Routes>
          <Route path="/goals/:goalId" element={<GoalDetailPage />} />
        </Routes>
      </MemoryRouter>
    )
    const purpose = screen.getByRole('textbox', { name: 'Goal purpose' })
    const revise = apiMocks.useReviseGoalDefinition().mutateAsync
    expect(purpose).toBeInstanceOf(HTMLTextAreaElement)
    purpose.focus()
    fireEvent.keyDown(purpose, { key: 'Enter', isComposing: true })
    fireEvent.keyDown(purpose, { key: 'Enter', shiftKey: true })
    expect(purpose).toHaveFocus()
    expect(revise).not.toHaveBeenCalled()
    const text = '建立安全垫。\n按月核对现金流。'
    fireEvent.change(purpose, { target: { value: text } })
    fireEvent.keyDown(purpose, { key: 'Enter' })
    expect(revise).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
      definition: expect.objectContaining({ purpose: text }),
    }))
  })

  it('confirms a resumed Goal through Sonner after the lifecycle command succeeds', async () => {
    const transition = vi.fn().mockResolvedValue({ goal: { ...goal, lifecycle_state: 'active' } })
    apiMocks.useTransitionGoalLifecycle.mockReturnValue({
      isPending: false,
      mutateAsync: transition,
    })
    apiMocks.useGoal.mockReturnValue({
      data: { ...goal, lifecycle_state: 'paused' } as Goal,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    })

    render(
      <MemoryRouter initialEntries={['/goals/goal-one']}>
        <Routes>
          <Route path="/goals/:goalId" element={<GoalDetailPage />} />
        </Routes>
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'Resume goal' }))

    await waitFor(() =>
      expect(transition).toHaveBeenCalledWith(
        expect.objectContaining({ goal_id: goal.id, to_state: 'active' })
      )
    )
    expect(toastMocks.success).toHaveBeenCalledWith('Goal resumed', { icon: toastIcons.resume })
  })

  it('shows the persisted funding binding on the Goal page', () => {
    apiMocks.useGoalFundingHistory.mockReturnValue({
      data: {
        availability: 'available',
        movements: [
          {
            transaction_id: 'goal-deposit-1',
            movement_kind: 'contribution',
            date: '2026-08-14',
            source_account_name: 'Primary checking',
            settled_amount: '500.0000',
            settled_currency: 'HKD',
          },
          {
            transaction_id: 'goal-release-1',
            movement_kind: 'release',
            date: '2026-08-14',
            source_account_name: 'Goal account',
            settled_amount: '50.00',
            settled_currency: 'HKD',
          },
        ],
      },
      isLoading: false,
      error: null,
    })
    apiMocks.useGoal.mockReturnValue({
      data: {
        ...goal,
        definition: {
          ...goal.definition,
          funding_plan: { currency: 'HKD', target_amount: '110000' },
        },
        funding: {
          binding_revision: 1,
          funding_mode: 'existing',
          funding_account: {
            id: '96bf6365-df38-419b-a123-8b2f65386f9a',
            name: '汇丰One(3197)',
            currency_code: 'HKD',
            is_virtual: false,
            current_balance: '28627',
          },
          current_amount: '28627',
          attributed_amount: '0',
          include_account_balance: true,
          status: 'open_ended',
        },
      } as Goal,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    })

    render(
      <MemoryRouter initialEntries={['/goals/goal-one']}>
        <Routes>
          <Route path="/goals/:goalId" element={<GoalDetailPage />} />
        </Routes>
      </MemoryRouter>
    )

    const fundingHeading = screen.getByRole('heading', { name: 'Funding' })
    expect(fundingHeading.nextElementSibling).toBeNull()
    const fundingAccountMenuTrigger = screen.getByRole('button', {
      name: 'Funding account 汇丰One(3197) menu',
    })
    expect(fundingAccountMenuTrigger).toHaveTextContent('汇丰One(3197)')
    expect(fundingAccountMenuTrigger).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(fundingAccountMenuTrigger)
    expect(fundingAccountMenuTrigger).toHaveAttribute('aria-expanded', 'true')
    const fundingAccountMenu = screen.getByRole('dialog', { name: 'Funding account actions' })
    expect(
      within(fundingAccountMenu).getByRole('button', { name: 'Include account balance' })
    ).toBeVisible()
    expect(within(fundingAccountMenu).getByRole('button', { name: 'Change account' })).toBeVisible()
    expect(within(fundingAccountMenu).getByRole('button', { name: 'Unlink account' })).toBeVisible()
    expect(within(fundingAccountMenu).getByRole('button', { name: 'Archive goal' })).toBeVisible()
    fireEvent.click(fundingAccountMenuTrigger)
    expect(fundingAccountMenuTrigger.querySelector('[data-card-thumbnail]')).toBeInTheDocument()
    expect(screen.queryByText('open ended')).not.toBeInTheDocument()
    expect(screen.queryByText('Existing account · HKD')).not.toBeInTheDocument()
    expect(screen.queryByText('Current funding')).not.toBeInTheDocument()
    expect(screen.getByText('26.02%')).toHaveClass('tabular-nums')
    expect(screen.getByText('26.02%')).not.toHaveClass('vestry-type-money')
    expect(screen.getByText('Target')).toBeInTheDocument()
    expect(screen.getByLabelText('28,627.00 HKD')).toHaveClass('vestry-type-money')
    expect(screen.getByLabelText('110,000.00 HKD')).toBeInTheDocument()
    expect(Number(
      screen.getByRole('progressbar', { name: 'Funding progress for 汇丰One(3197)' })
        .getAttribute('aria-valuenow')
    )).toBeCloseTo(28627 / 110000 * 100, 8)
    expect(screen.getByRole('button', { name: 'Deposit' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Withdraw' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Change binding' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove binding' })).toBeInTheDocument()
    expect(
      screen.queryByRole('switch', { name: 'Include account balance' })
    ).not.toBeInTheDocument()
    expect(screen.getByText('Deposit history')).toBeInTheDocument()
    expect(screen.getByText('Primary checking')).toBeInTheDocument()
    expect(screen.getByLabelText('500.00 HKD')).toBeInTheDocument()
    expect(screen.queryByLabelText('500.0000 HKD')).not.toBeInTheDocument()
    expect(screen.queryByText('Goal account')).not.toBeInTheDocument()
  })

  it('adds a catalog metric with a complete factor rule and saves it in the revision', async () => {
    const revise = vi.fn().mockResolvedValue({ goal })
    apiMocks.useReviseGoalDefinition.mockReturnValue({ isPending: false, mutateAsync: revise })
    render(
      <MemoryRouter initialEntries={['/goals/goal-one']}>
        <Routes>
          <Route path="/goals/:goalId" element={<GoalDetailPage />} />
        </Routes>
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('tab', { name: 'Settings' }))
    expect(screen.getByRole('textbox', { name: 'Savings rate healthy boundary' })).toHaveValue('20')
    expect(
      within(screen.getByLabelText('Savings rate metric rule')).getAllByText('%')
    ).toHaveLength(2)

    fireEvent.click(screen.getByRole('combobox', { name: 'Goal metrics' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Net worth' }))
    expect(within(screen.getByLabelText('Net worth metric rule')).getAllByText('HKD')).toHaveLength(
      2
    )
    expect(screen.queryByRole('combobox', { name: 'Net worth window' })).not.toBeInTheDocument()
    fireEvent.change(screen.getByRole('textbox', { name: 'Net worth healthy boundary' }), {
      target: { value: '1000000' },
    })
    fireEvent.change(screen.getByRole('textbox', { name: 'Net worth critical boundary' }), {
      target: { value: '100000' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(revise).toHaveBeenCalledOnce())
    expect(revise.mock.calls[0][0].definition.factors).toEqual([
      expect.objectContaining({ metric_key: factor.metric_key, presentation_role: 'primary' }),
      {
        metric_key: 'net_worth',
        enabled: true,
        scope: { type: 'ledger' },
        window: { kind: 'current_position' },
        presentation_role: 'supporting',
        health_effect: 'required',
        direction: 'at_least',
        healthy_boundary: '1000000',
        critical_boundary: '100000',
      },
    ])
  })

  it('renders monetary analytics values through MoneyParts', () => {
    const moneyFactor = { ...factor, unit: 'HKD' }
    const moneyGoal = {
      ...goal,
      definition: { ...goal.definition, factors: [moneyFactor] },
      assessment: {
        ...goal.assessment,
        factors: [
          {
            ...goal.assessment?.factors[0],
            observation: { availability: 'available', canonical_value: '23.456' },
          },
        ],
      },
    } as unknown as Goal
    const moneySeries = {
      ...series,
      series: [{ ...series.series[0], unit: 'HKD' }],
    } as unknown as GoalMetricSeries
    apiMocks.useGoal.mockReturnValue({
      data: moneyGoal,
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    })
    apiMocks.useGoalMetricSeries.mockReturnValue({ data: moneySeries, isLoading: false })

    render(
      <MemoryRouter initialEntries={['/goals/goal-one']}>
        <Routes>
          <Route path="/goals/:goalId" element={<GoalDetailPage />} />
        </Routes>
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('tab', { name: 'Analytics' }))
    const healthStatus = screen.getByText('On track').closest('[data-health-state]')
    expect(healthStatus).toHaveAttribute('data-health-state', 'onTrack')
    expect(healthStatus?.querySelector('svg')).toHaveAttribute('viewBox', '0 0 16 16')
    expect(screen.getAllByLabelText('23.46 HKD')).toHaveLength(2)
    expect(screen.getByLabelText('20.00 HKD')).toBeInTheDocument()
  })
})

describe('goal metric chart tooltip', () => {
  it('matches the Sites tooltip content hierarchy', () => {
    const { container } = render(
      <GoalMetricTooltip
        active
        label="Savings rate"
        unit="percent"
        payload={[
          {
            payload: {
              date: '2026-08-09',
              label: 'Aug 9',
              value: 23.456,
              raw: '23.456',
              health: 'unknown',
            },
          },
        ]}
      />
    )

    expect(screen.getByText('Savings rate')).toBeInTheDocument()
    expect(screen.getByText('23.46%')).toBeInTheDocument()
    expect(screen.queryByText('Aug 9')).not.toBeInTheDocument()
    expect(container.firstChild).toHaveClass('bg-background', 'ring-1', 'rounded-md')
    const marker = container.querySelector('[aria-hidden="true"]')
    expect(marker).toHaveClass('size-1.5')
    expect(marker).toHaveStyle({ backgroundColor: '#2e9bf4' })
  })

  it('renders monetary tooltip values through MoneyParts', () => {
    render(
      <GoalMetricTooltip
        active
        label="Monthly spending"
        unit="HKD"
        payload={[
          {
            payload: {
              date: '2026-08-09',
              label: 'Aug 9',
              value: 1234.567,
              raw: '1234.567',
              health: 'unknown',
            },
          },
        ]}
      />
    )

    expect(screen.getByLabelText('1,234.57 HKD')).toBeInTheDocument()
  })
})

describe('goal metric series', () => {
  it('selects exactly one factor by rule id without cross-goal normalization', () => {
    expect(buildMetricSeries(series, factor)).toEqual([
      { date: '2026-07-31', label: 'Jul 31', value: 18.5, raw: '18.5', health: 'unknown' },
      { date: '2026-08-09', label: 'Aug 9', value: 23.456, raw: '23.456', health: 'unknown' },
    ])
  })
})
