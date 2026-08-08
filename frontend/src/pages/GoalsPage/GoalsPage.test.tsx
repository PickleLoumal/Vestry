import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import GoalsPage, {
  FACTOR_BOARD_SYNC_ID,
  FACTOR_CHART_LINE_STYLES,
  FACTOR_GAP_AREA_STYLE,
  FACTOR_PARTIAL_SERIES_STYLE,
  buildFactorHistoryRows,
  factorGapDecimalRange,
  factorGapRange,
  goalHistoryRangeError,
  goalHistoryStartDate,
} from './index'

const apiMocks = vi.hoisted(() => ({
  useGoals: vi.fn(),
  useGoalHealthSeries: vi.fn(),
  useGoalHealthSeriesBatch: vi.fn(),
  useTransitionGoalLifecycle: vi.fn(),
}))

vi.mock('@/components/goals/api', () => ({
  useGoals: apiMocks.useGoals,
  useGoalHealthSeries: apiMocks.useGoalHealthSeries,
  useGoalHealthSeriesBatch: apiMocks.useGoalHealthSeriesBatch,
  useTransitionGoalLifecycle: apiMocks.useTransitionGoalLifecycle,
}))
vi.mock('@/components/goals/GoalCreateDialog', () => ({
  GoalCreateDialog: () => null,
}))
vi.mock('@/components/goals/GoalFundingActions', () => ({
  GoalFundingActions: () => <button type="button">Add funds</button>,
}))

const factor = {
  id: 'factor-1',
  identity_key: 'liquidity_coverage_months:ledger:trailing_months:3',
  metric_key: 'liquidity_coverage_months',
  label: 'Liquidity coverage',
  unit: 'months',
  scope: { type: 'ledger' as const },
  window: { kind: 'trailing_months' as const, months: 3 },
  enabled: true,
  presentation_role: 'primary' as const,
  health_effect: 'required' as const,
  direction: 'at_least' as const,
  healthy_boundary: '6',
  critical_boundary: '4',
  position: 0,
}

const freshness = {
  status: 'fresh' as const,
  as_of: '2026-08-07',
  captured_at: '2026-08-07T23:59:59Z',
  evaluator_version: 'goal-evaluator-v1',
}

const assessmentScope = {
  scope_kind: 'goal_assessment' as const,
  ledger_id: 'ledger-1',
  goal_id: 'goal-1',
  definition_revision_id: 'revision-1',
  period_end: '2026-08-07',
  period_state: 'current_partial' as const,
  evaluator_version: 'goal-evaluator-v1',
  factor_rules: [
    {
      factor_rule_id: factor.id,
      identity_key: factor.identity_key,
      unit: factor.unit,
      healthy_boundary: factor.healthy_boundary,
      critical_boundary: factor.critical_boundary,
      direction: factor.direction,
      health_effect: factor.health_effect,
    },
  ],
}

const assessment = {
  assessed_at: '2026-08-07T23:59:59Z',
  data_as_of: '2026-08-07',
  evaluator_version: 'goal-evaluator-v1',
  availability: 'partial' as const,
  scope_payload: assessmentScope,
  scope_fingerprint: 'b'.repeat(64),
  health: 'at_risk' as const,
  completeness: 'partial' as const,
  weakest_factor_rule_id: 'factor-1',
  health_inputs: [
    {
      factor_rule_id: factor.id,
      metric_key: factor.metric_key,
      health: 'at_risk' as const,
      health_effect: factor.health_effect,
      availability: 'partial' as const,
      is_partial: true,
      source_record_key: 'goal-1:factor-1:2026-08-07',
      source_revision: 'ledger_positions_flows@1:abc',
    },
  ],
  factors: [
    {
      factor_rule_id: 'factor-1',
      metric_key: factor.metric_key,
      label: factor.label,
      health: 'at_risk' as const,
      signed_gap: '-0.6',
      normalized_margin: '-0.3',
      observation: {
        id: 'observation-1',
        metric_key: factor.metric_key,
        window_start: '2026-06-01',
        window_end: '2026-08-07',
        canonical_value: '5.4',
        value_kind: 'current_period_run_rate' as const,
        special_state: null,
        period_state: 'current_partial' as const,
        unit: 'months',
        measure: 'coverage_duration_months',
        aggregation: 'closing_liquid_assets_over_average_monthly_expense',
        availability: 'partial' as const,
        is_partial: true,
        unavailable_reason: null,
        unavailable_details: null,
        source_kind: 'ledger',
        source_record_key: 'goal-1:factor-1:2026-08-07',
        source_revision: 'ledger_positions_flows@1:abc',
        source_locator: factor.metric_key,
        scope_payload: {
          scope_kind: 'goal_factor_observation' as const,
          ledger_id: 'ledger-1',
          metric_key: factor.metric_key,
          unit: factor.unit,
          reporting_currency: 'HKD',
          scope: factor.scope,
          window: factor.window,
          window_start: '2026-06-01',
          window_end: '2026-08-07',
          period_state: 'current_partial' as const,
          evaluator_version: 'goal-evaluator-v1',
        },
        scope_fingerprint: 'a'.repeat(64),
        evaluator_version: 'goal-evaluator-v1',
        calculated_at: '2026-08-07T23:59:58Z',
        captured_at: '2026-08-07T23:59:59Z',
        derivation: null,
      },
    },
  ],
}

const goal = {
  id: 'goal-1',
  lifecycle_state: 'active' as const,
  allowed_lifecycle_targets: ['paused', 'archived'] as const,
  definition: {
    id: 'revision-1',
    revision_number: 1,
    title: 'Emergency resilience',
    purpose: 'Keep household liquidity resilient.',
    importance: 'essential' as const,
    effective_from: '2026-06-01',
    factors: [factor],
    funding_plan: null,
    metadata: {},
    recorded_at: '2026-06-01T00:00:00Z',
  },
  assessment,
  funding: null,
  created_at: '2026-06-01T00:00:00Z',
  updated_at: '2026-08-07T00:00:00Z',
}

const series = {
  goal_id: goal.id,
  title: goal.definition.title,
  lifecycle_state: goal.lifecycle_state,
  importance: goal.definition.importance,
  current_or_last_health: 'at_risk' as const,
  weakest_factor_rule_id: factor.id,
  points: [
    {
      snapshot_id: null,
      origin: 'live' as const,
      period_start: '2026-06-01',
      period_end: '2026-08-07',
      definition_effective_from: '2026-06-01',
      period_state: 'current_partial' as const,
      definition_revision_id: 'revision-1',
      evaluator_version: 'goal-evaluator-v1',
      availability: 'partial' as const,
      scope_payload: assessmentScope,
      scope_fingerprint: 'b'.repeat(64),
      source_revision: 'ledger_positions_flows@1:abc',
      captured_at: '2026-08-07T23:59:59Z',
      health: 'at_risk' as const,
      completeness: 'partial' as const,
      weakest_factor_rule_id: 'factor-1',
      health_inputs: assessment.health_inputs,
      factor_rules: [factor],
      factors: assessment.factors,
    },
  ],
}

const fundingGoal = {
  ...goal,
  id: 'goal-funding-only',
  definition: {
    ...goal.definition,
    id: 'revision-funding-only',
    title: 'Japan trip',
    factors: [],
    funding_plan: { currency: 'HKD', target_amount: '50000' },
  },
  assessment: null,
  funding: {
    binding_revision: 1,
    funding_mode: 'virtual' as const,
    funding_account: {
      id: 'goal-account-japan',
      name: 'Japan trip account',
      currency_code: 'HKD',
      is_virtual: true,
      current_balance: '10000',
    },
    current_amount: '10000',
    status: 'below_target' as const,
    source_breakdown: [],
    availability: 'available' as const,
    as_of: '2026-08-07',
    captured_at: '2026-08-07T23:59:59Z',
    source_record_key: 'goal-funding-only:funding:1',
    source_revision: 'ledger@1',
    scope_payload: {
      scope_kind: 'goal_funding_progress' as const,
      ledger_id: 'ledger-1',
      goal_id: 'goal-funding-only',
      definition_revision_id: 'revision-funding-only',
      binding_revision: 1,
      funding_account_id: 'goal-account-japan',
      currency: 'HKD',
      as_of: '2026-08-07',
      evaluator_version: 'goal-funding-v1',
    },
    scope_fingerprint: 'd'.repeat(64),
    evaluator_version: 'goal-funding-v1',
  },
}

describe('GoalsPage', () => {
  beforeEach(() => {
    apiMocks.useGoals.mockReturnValue({
      data: {
        goals: [goal],
        total: 1,
        health_goal_total: 1,
        health_counts: { healthy: 0, at_risk: 1, critical: 0, unknown: 0 },
        as_of: '2026-08-07',
        freshness,
      },
      isLoading: false,
      error: null,
    })
    apiMocks.useGoalHealthSeriesBatch.mockReturnValue({
      data: {
        series: [series],
        grain: 'month',
        scope_payload: {
          scope_kind: 'goal_health_series_batch',
          ledger_id: 'ledger-1',
          timezone: 'Asia/Shanghai',
          reporting_currency: 'HKD',
          goal_ids: ['goal-1'],
          factor_keys: [factor.identity_key],
          start_date: '2025-09-01',
          end_date: '2026-08-07',
          as_of: '2026-08-07',
          include_partial: true,
          grain: 'month',
          evaluator_version: 'goal-evaluator-v1',
        },
        scope_fingerprint: 'c'.repeat(64),
        as_of: '2026-08-07',
        freshness,
      },
      isLoading: false,
      isError: false,
    })
    apiMocks.useGoalHealthSeries.mockReturnValue({
      data: series,
      isLoading: false,
      isError: false,
    })
    apiMocks.useTransitionGoalLifecycle.mockReturnValue({ mutate: vi.fn(), isPending: false })
  })

  it('renders the portfolio factor board with actual, boundaries, gap, and partial state', () => {
    render(<GoalsPage />)

    expect(apiMocks.useGoals).toHaveBeenCalledWith(['draft', 'active', 'paused'])
    expect(screen.getByText('Factor health')).toBeInTheDocument()
    expect(screen.getAllByText('Emergency resilience').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Liquidity coverage').length).toBeGreaterThan(0)
    expect(screen.getByText('Gap -0.6 mo · Partial period')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '3M' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '6M' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '12M' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /evaluate/i })).not.toBeInTheDocument()
  })

  it('shares hover and keyboard focus highlighting, while click pins and unpins it', () => {
    render(<GoalsPage />)

    const board = screen.getByRole('region', { name: 'Factor health board' })
    const goalControl = within(board).getByRole('button', { name: 'Emergency resilience' })
    expect(goalControl).toHaveAttribute('data-highlighted', 'false')
    expect(goalControl).toHaveAttribute('aria-pressed', 'false')

    fireEvent.mouseEnter(goalControl)
    expect(goalControl).toHaveAttribute('data-highlighted', 'true')
    fireEvent.mouseLeave(goalControl)
    expect(goalControl).toHaveAttribute('data-highlighted', 'false')

    fireEvent.focus(goalControl)
    expect(goalControl).toHaveAttribute('data-highlighted', 'true')
    fireEvent.blur(goalControl)
    expect(goalControl).toHaveAttribute('data-highlighted', 'false')

    fireEvent.click(goalControl)
    expect(goalControl).toHaveAttribute('aria-pressed', 'true')
    expect(goalControl).toHaveAttribute('data-highlighted', 'true')
    fireEvent.click(goalControl)
    expect(goalControl).toHaveAttribute('aria-pressed', 'false')
    expect(goalControl).toHaveAttribute('data-highlighted', 'false')
  })

  it('keeps lifecycle, factor health, and completeness visibly separate', () => {
    render(<GoalsPage />)

    expect(screen.getAllByText('At risk').length).toBeGreaterThan(0)
    expect(screen.getByText('partial')).toBeInTheDocument()
    expect(screen.getAllByText(/essential · active/i).length).toBeGreaterThan(0)
    expect(screen.queryByText('On track')).not.toBeInTheDocument()
  })

  it('excludes funding-only Goals from health counts and the factor board', () => {
    const fullyFundedGoal = {
      ...fundingGoal,
      funding: {
        ...fundingGoal.funding,
        current_amount: '50000',
        status: 'funded' as const,
        funding_account: {
          ...fundingGoal.funding.funding_account,
          current_balance: '50000',
        },
      },
    }
    apiMocks.useGoals.mockReturnValue({
      data: {
        goals: [goal, fullyFundedGoal],
        total: 2,
        health_goal_total: 1,
        health_counts: { healthy: 1, at_risk: 1, critical: 0, unknown: 1 },
        as_of: '2026-08-07',
        freshness,
      },
      isLoading: false,
      error: null,
    })

    render(<GoalsPage />)

    expect(screen.getByLabelText('Healthy Goals')).toHaveTextContent('0')
    expect(screen.getByLabelText('Unknown Goals')).toHaveTextContent('0')
    expect(screen.getByText('Funding-only')).toBeInTheDocument()
    expect(
      within(screen.getByRole('region', { name: 'Factor health board' })).queryByText('Japan trip')
    ).not.toBeInTheDocument()
  })

  it('shows a combined Goal in both factor and funding surfaces without merging their states', () => {
    const combinedGoal = {
      ...goal,
      id: 'goal-combined',
      definition: {
        ...goal.definition,
        id: 'revision-combined',
        title: 'Emergency reserve',
        funding_plan: { currency: 'HKD', target_amount: '50000' },
      },
      funding: {
        ...fundingGoal.funding,
        scope_payload: {
          ...fundingGoal.funding.scope_payload,
          goal_id: 'goal-combined',
          definition_revision_id: 'revision-combined',
        },
      },
    }
    apiMocks.useGoals.mockReturnValue({
      data: {
        goals: [combinedGoal],
        total: 1,
        health_goal_total: 1,
        health_counts: { healthy: 0, at_risk: 1, critical: 0, unknown: 0 },
        as_of: '2026-08-07',
        freshness,
      },
      isLoading: false,
      error: null,
    })
    apiMocks.useGoalHealthSeriesBatch.mockReturnValue({
      data: {
        series: [{ ...series, goal_id: combinedGoal.id, title: combinedGoal.definition.title }],
      },
      isLoading: false,
      isError: false,
    })

    render(<GoalsPage />)

    expect(screen.getByRole('region', { name: 'Factor health board' })).toBeInTheDocument()
    expect(screen.getByText('Factor history')).toBeInTheDocument()
    expect(screen.getByText('Funding')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add funds' })).toBeInTheDocument()
    expect(screen.getAllByText('At risk').length).toBeGreaterThan(0)
  })

  it('renders funding headlines and factor-table Decimals exactly above 2^53', () => {
    const exactActual = '9007199254740993.123456'
    const exactHealthy = '9007199254740993.999999'
    const exactCritical = '9007199254740993.123455'
    const exactFunding = '9007199254740993.12'
    const precisionFactor = {
      ...factor,
      healthy_boundary: exactHealthy,
      critical_boundary: exactCritical,
    }
    const precisionAssessment = {
      ...assessment,
      factors: [
        {
          ...assessment.factors[0],
          signed_gap: '0.000001',
          observation: {
            ...assessment.factors[0].observation,
            canonical_value: exactActual,
            availability: 'available' as const,
            is_partial: false,
          },
        },
      ],
    }
    const precisionGoal = {
      ...goal,
      definition: {
        ...goal.definition,
        factors: [precisionFactor],
        funding_plan: {
          currency: 'HKD',
          target_amount: '9007199254740999.99',
        },
      },
      assessment: precisionAssessment,
      funding: {
        ...fundingGoal.funding,
        current_amount: exactFunding,
        funding_account: {
          ...fundingGoal.funding.funding_account,
          current_balance: exactFunding,
        },
      },
    }
    apiMocks.useGoals.mockReturnValue({
      data: {
        goals: [precisionGoal],
        total: 1,
        health_goal_total: 1,
        health_counts: { healthy: 0, at_risk: 1, critical: 0, unknown: 0 },
        as_of: '2026-08-07',
        freshness,
      },
      isLoading: false,
      error: null,
    })

    render(<GoalsPage />)

    expect(screen.getByText('HK$9,007,199,254,740,993.12')).toBeInTheDocument()
    expect(screen.getByText(/Target HK\$9,007,199,254,740,999\.99/)).toBeInTheDocument()
    const factorTable = screen.getByRole('table')
    expect(within(factorTable).getByText('9,007,199,254,740,993.123456 mo')).toBeInTheDocument()
    expect(within(factorTable).getByText('+0.000001 mo')).toBeInTheDocument()
    expect(within(factorTable).getByText('≥ 9,007,199,254,740,993.999999 mo')).toBeInTheDocument()
    expect(within(factorTable).getByText('< 9,007,199,254,740,993.123455 mo')).toBeInTheDocument()
  })

  it('archives an unfunded Goal through the lifecycle command with frozen state identity', () => {
    const mutate = vi.fn()
    apiMocks.useTransitionGoalLifecycle.mockReturnValue({ mutate, isPending: false })

    render(<GoalsPage />)
    fireEvent.click(screen.getByRole('button', { name: 'Archive goal' }))

    expect(mutate).toHaveBeenCalledWith({
      goal_id: goal.id,
      idempotency_key: expect.any(String),
      expected_state: {
        definition_revision_id: goal.definition.id,
        lifecycle_state: goal.lifecycle_state,
        funding_binding_revision: null,
      },
      to_state: 'archived',
      reason: 'Archived from Goals workspace',
    })
  })

  it('offers the explicit binding command when a funding plan has no account', () => {
    apiMocks.useGoals.mockReturnValue({
      data: {
        goals: [{ ...fundingGoal, funding: null }],
        total: 1,
        health_goal_total: 0,
        health_counts: { healthy: 0, at_risk: 0, critical: 0, unknown: 0 },
        as_of: '2026-08-07',
        freshness,
      },
      isLoading: false,
      error: null,
    })

    render(<GoalsPage />)

    expect(screen.getByRole('button', { name: 'Bind funding account' })).toBeInTheDocument()
    expect(screen.getByText('No account bound')).toBeInTheDocument()
  })

  it('requires a funded virtual account to be emptied before rebind or unbind', () => {
    apiMocks.useGoals.mockReturnValue({
      data: {
        goals: [fundingGoal],
        total: 1,
        health_goal_total: 0,
        health_counts: { healthy: 0, at_risk: 0, critical: 0, unknown: 0 },
        as_of: '2026-08-07',
        freshness,
      },
      isLoading: false,
      error: null,
    })

    render(<GoalsPage />)

    expect(
      screen.getByText(/Release all funds before changing or removing this funding account/)
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Change binding' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Remove binding' })).not.toBeInTheDocument()
  })

  it('offers rebind and unbind only when a virtual funding account is empty', () => {
    apiMocks.useGoals.mockReturnValue({
      data: {
        goals: [
          {
            ...fundingGoal,
            funding: {
              ...fundingGoal.funding,
              current_amount: '0',
              funding_account: { ...fundingGoal.funding.funding_account, current_balance: '0' },
            },
          },
        ],
        total: 1,
        health_goal_total: 0,
        health_counts: { healthy: 0, at_risk: 0, critical: 0, unknown: 0 },
        as_of: '2026-08-07',
        freshness,
      },
      isLoading: false,
      error: null,
    })

    render(<GoalsPage />)

    expect(screen.getByRole('button', { name: 'Change binding' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove binding' })).toBeInTheDocument()
  })

  it('excludes disabled legacy factors from health while keeping them visible in the definition', () => {
    const disabledGoal = {
      ...goal,
      id: 'goal-disabled-factor',
      definition: {
        ...goal.definition,
        id: 'revision-disabled-factor',
        factors: [{ ...factor, id: 'disabled-factor', enabled: false }],
        funding_plan: { currency: 'HKD', target_amount: null },
      },
      assessment: null,
    }
    apiMocks.useGoals.mockReturnValue({
      data: {
        goals: [disabledGoal],
        total: 1,
        health_goal_total: 0,
        health_counts: { healthy: 0, at_risk: 0, critical: 0, unknown: 0 },
        as_of: '2026-08-07',
        freshness,
      },
      isLoading: false,
      error: null,
    })

    render(<GoalsPage />)

    expect(screen.getByLabelText('Unknown Goals')).toHaveTextContent('0')
    expect(screen.queryByRole('region', { name: 'Factor health board' })).not.toBeInTheDocument()
    expect(screen.getAllByText('Factors disabled').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Disabled').length).toBeGreaterThan(0)
    expect(screen.queryByText('Factor history')).not.toBeInTheDocument()
  })

  it('matches same-metric history by the complete factor window identity', () => {
    const twelveMonthFactor = {
      ...factor,
      id: 'factor-12-months',
      identity_key: 'liquidity_coverage_months:ledger:trailing_months:12',
      window: { kind: 'trailing_months' as const, months: 12 },
      healthy_boundary: '9',
      critical_boundary: '6',
    }
    const twelveMonthAssessment = {
      ...assessment.factors[0],
      factor_rule_id: twelveMonthFactor.id,
      signed_gap: '-0.2',
      observation: {
        ...assessment.factors[0].observation,
        canonical_value: '8.8',
        window_start: '2025-09-01',
        availability: 'available' as const,
        is_partial: false,
      },
    }
    const rows = buildFactorHistoryRows(
      [
        {
          ...series.points[0],
          factor_rules: [factor, twelveMonthFactor],
          factors: [assessment.factors[0], twelveMonthAssessment],
        },
      ],
      twelveMonthFactor
    )

    expect(rows).toEqual([
      expect.objectContaining({ actual: 8.8, healthy: 9, critical: 6, gap: -0.2 }),
    ])
  })

  it('breaks actual lines and applies revised boundaries only at their observation point', () => {
    const closedAssessment = {
      ...assessment.factors[0],
      health: 'healthy' as const,
      signed_gap: '0.5',
      observation: {
        ...assessment.factors[0].observation,
        canonical_value: '6.5',
        availability: 'available' as const,
        is_partial: false,
      },
    }
    const revisedFactor = {
      ...factor,
      id: 'factor-revision-2',
      healthy_boundary: '7',
      critical_boundary: '5',
    }
    const revisedAssessment = {
      ...closedAssessment,
      factor_rule_id: revisedFactor.id,
      signed_gap: null,
      health: 'unknown' as const,
      observation: {
        ...closedAssessment.observation,
        canonical_value: '6.8',
      },
    }
    const rows = buildFactorHistoryRows(
      [
        {
          ...series.points[0],
          period_start: '2026-05-01',
          period_end: '2026-07-31',
          definition_effective_from: '2026-01-01',
          factor_rules: [factor],
          factors: [closedAssessment],
        },
        {
          ...series.points[0],
          period_start: '2026-06-01',
          period_end: '2026-08-07',
          definition_effective_from: '2026-08-01',
          factor_rules: [revisedFactor],
          factors: [revisedAssessment],
        },
      ],
      factor
    )

    expect(rows).toEqual([
      expect.objectContaining({
        date: '2026-07-31',
        definitionEffectiveFrom: '2026-01-01',
        actual: 6.5,
        healthy: 6,
        critical: 4,
      }),
      expect.objectContaining({
        date: '2026-08-07',
        definitionEffectiveFrom: '2026-08-01',
        actual: null,
        healthy: 7,
        critical: 5,
        health: 'unknown',
      }),
    ])
    expect(FACTOR_CHART_LINE_STYLES).toEqual({
      actual: { type: 'monotone', strokeDasharray: null },
      healthy: { type: 'stepAfter', strokeDasharray: '7 5' },
      critical: { type: 'stepAfter', strokeDasharray: '3 5' },
    })
    expect(FACTOR_BOARD_SYNC_ID).toBe('goal-factor-board')
    expect(FACTOR_GAP_AREA_STYLE).toMatchObject({
      type: 'monotone',
      connectNulls: false,
    })
    expect(FACTOR_PARTIAL_SERIES_STYLE).toMatchObject({
      stroke: 'transparent',
      strokeWidth: 0,
      connectNulls: false,
    })
    expect(factorGapRange(6.5, 6)).toEqual([6, 6.5])
    expect(factorGapRange(null, 6)).toBeNull()
    expect(factorGapDecimalRange('9007199254740993.123456', '9007199254740993.123455')).toEqual([
      '9007199254740993.123455',
      '9007199254740993.123456',
    ])

    const partialRows = buildFactorHistoryRows(series.points, factor)
    expect(partialRows[0]).toMatchObject({
      actual: null,
      partialActual: 5.4,
      availability: 'partial',
    })
    expect(factorGapRange(partialRows[0].actual, partialRows[0].healthy)).toBeNull()
  })

  it('uses inclusive calendar months beginning on the first day', () => {
    expect(goalHistoryStartDate('2024-08-31', 6)).toBe('2024-03-01')
    expect(goalHistoryStartDate('2025-03-31', 1)).toBe('2025-03-01')
    expect(goalHistoryStartDate('2026-08-07', 3)).toBe('2026-06-01')
    expect(goalHistoryRangeError('2021-09-01', '2026-08-07', '2026-08-07')).toBeNull()
    expect(goalHistoryRangeError('2021-08-01', '2026-08-07', '2026-08-07')).toMatch(/60/)
  })

  it('supports a validated custom period through the same batch query', () => {
    render(<GoalsPage />)

    fireEvent.click(screen.getByRole('button', { name: 'Custom' }))
    fireEvent.change(screen.getByLabelText('Custom start'), {
      target: { value: '2026-01-15' },
    })
    fireEvent.change(screen.getByLabelText('Custom end'), {
      target: { value: '2026-07-31' },
    })
    expect(apiMocks.useGoalHealthSeriesBatch).toHaveBeenLastCalledWith(['goal-1'], {
      startDate: '2026-01-15',
      endDate: '2026-07-31',
    })

    fireEvent.change(screen.getByLabelText('Custom start'), {
      target: { value: '2020-01-01' },
    })
    expect(screen.getByRole('alert')).toHaveTextContent(/60 inclusive calendar months/)
    expect(apiMocks.useGoalHealthSeriesBatch).toHaveBeenLastCalledWith([], {
      startDate: '2020-01-01',
      endDate: '2026-07-31',
    })
  })

  it('renders factor history failures as explicit error states', () => {
    apiMocks.useGoalHealthSeriesBatch.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
    })
    apiMocks.useGoalHealthSeries.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
    })

    render(<GoalsPage />)

    expect(screen.getByText('Factor health history could not be loaded.')).toBeInTheDocument()
    expect(screen.getByText('Factor history could not be loaded.')).toBeInTheDocument()
  })
})
