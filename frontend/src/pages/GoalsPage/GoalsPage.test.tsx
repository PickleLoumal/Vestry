import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { Goal, GoalHealthSeries } from '@/components/goals/api'
import GoalsPage, {
  buildGoalBaselineRows,
  buildIndexedGoalChartModel,
  formatTwoDecimalValue,
  normalizeGoalAttainment,
} from './index'

const apiMocks = vi.hoisted(() => ({
  useGoals: vi.fn(),
  useGoalHealthSeriesBatch: vi.fn(),
}))

vi.mock('@/components/goals/api', () => ({
  useGoals: apiMocks.useGoals,
  useGoalHealthSeriesBatch: apiMocks.useGoalHealthSeriesBatch,
}))
vi.mock('@/components/goals/GoalCreateDialog', () => ({ GoalCreateDialog: () => null }))
vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: ({ actions }: { actions: React.ReactNode }) => (
    <header>{actions}</header>
  ),
}))
vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  LineChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  CartesianGrid: () => null,
  XAxis: () => null,
  YAxis: () => null,
  Tooltip: () => null,
  ReferenceLine: ({ y, label }: { y: number; label: { value: string } }) => (
    <span data-reference-line={y}>{label.value}</span>
  ),
  Line: ({ dataKey, name }: { dataKey: string; name: string }) => (
    <span data-line={dataKey}>{name}</span>
  ),
}))

const factorTemplate = {
  id: 'factor-months',
  identity_key: 'liquidity_coverage_months:ledger:trailing_months:3',
  metric_key: 'liquidity_coverage_months',
  label: 'Savings rate',
  unit: 'percent',
  scope: { type: 'ledger' as const },
  window: { kind: 'trailing_months' as const, months: 3 },
  enabled: true,
  presentation_role: 'primary' as const,
  health_effect: 'required' as const,
  direction: 'at_least' as const,
  healthy_boundary: '10',
  critical_boundary: '0',
  position: 0,
}

function factorGoal({
  id,
  title,
  actual,
  label = 'Savings rate',
  unit = 'percent',
  critical = '0',
  healthy = '10',
}: {
  id: string
  title: string
  actual: string
  label?: string
  unit?: string
  critical?: string
  healthy?: string
}) {
  const factor = {
    ...factorTemplate,
    id: `${id}-factor`,
    identity_key: `${id}:factor`,
    metric_key: `${id}_metric`,
    label,
    unit,
    critical_boundary: critical,
    healthy_boundary: healthy,
  }
  return {
    id,
    lifecycle_state: 'active',
    allowed_lifecycle_targets: ['paused'],
    definition: {
      id: `${id}-revision`,
      revision_number: 1,
      title,
      purpose: 'Maintain resilience.',
      importance: 'essential',
      effective_from: '2026-06-01',
      factors: [factor],
      funding_plan: null,
      metadata: {},
      recorded_at: '2026-06-01T00:00:00Z',
    },
    assessment: {
      health: 'at_risk',
      factors: [
        {
          factor_rule_id: factor.id,
          health: 'at_risk',
          observation: {
            availability: 'available',
            canonical_value: actual,
            is_partial: false,
          },
        },
      ],
    },
    funding: null,
    created_at: '2026-06-01T00:00:00Z',
    updated_at: '2026-08-09T00:00:00Z',
  } as unknown as Goal
}

const emergencyGoal = factorGoal({
  id: 'goal-emergency',
  title: 'Emergency resilience',
  actual: '5.445',
})
const runwayGoal = factorGoal({
  id: 'goal-runway',
  title: 'Business runway',
  actual: '8.125',
  label: 'Liquidity coverage',
  unit: 'months',
  critical: '5',
  healthy: '7',
})
const fundingGoal = {
  ...emergencyGoal,
  id: 'goal-trip',
  definition: {
    ...emergencyGoal.definition,
    id: 'goal-trip-revision',
    title: 'Japan trip',
    factors: [],
    funding_plan: { currency: 'HKD', target_amount: '50000.555' },
  },
  assessment: null,
  funding: { current_amount: '10000.125' },
} as unknown as Goal

function healthSeries(goal: Goal, actual: string): GoalHealthSeries {
  const rule = goal.definition.factors[0]
  return {
    goal_id: goal.id,
    points: [
      {
        period_end: '2026-08-09',
        factor_rules: [rule],
        factors: [
          {
            factor_rule_id: rule.id,
            observation: {
              availability: 'available',
              canonical_value: actual,
            },
          },
        ],
      },
    ],
  } as unknown as GoalHealthSeries
}

const series = [healthSeries(emergencyGoal, '5.445'), healthSeries(runwayGoal, '8.125')]

describe('GoalsPage', () => {
  beforeEach(() => {
    apiMocks.useGoals.mockReturnValue({
      data: { goals: [emergencyGoal, runwayGoal, fundingGoal], as_of: '2026-08-09' },
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    })
    apiMocks.useGoalHealthSeriesBatch.mockReturnValue({
      data: { series },
      isLoading: false,
      isError: false,
    })
  })

  it('renders one genuinely full-width indexed chart followed by one full-width goal list', () => {
    render(<GoalsPage />)

    expect(screen.getByText('Goal performance')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'All goals' })).toBeInTheDocument()
    expect(screen.getAllByText('Emergency resilience').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Business runway').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Japan trip').length).toBeGreaterThan(0)
    expect(screen.queryByText('Factor matrix')).not.toBeInTheDocument()
    expect(screen.queryByText('Factor history')).not.toBeInTheDocument()

    const chart = screen.getByRole('figure', { name: 'Goal performance index chart' })
    expect(chart).toHaveClass('w-full')
    expect(chart.parentElement?.className).not.toContain('grid-cols-2')
    expect(screen.getAllByText('Savings rate').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Liquidity coverage').length).toBeGreaterThan(0)
    expect(screen.queryByText('Emergency resilience actual')).not.toBeInTheDocument()
    expect(screen.getByText('Healthy 100.00')).toBeInTheDocument()
    expect(screen.getByText('Critical 0.00')).toBeInTheDocument()
  })

  it('rounds every displayed value to two decimals and renders money through MoneyParts', () => {
    render(<GoalsPage />)

    expect(screen.getByText('5.45%')).toBeInTheDocument()
    expect(screen.getByText('8.13 months')).toBeInTheDocument()
    expect(screen.getByLabelText('10,000.13 HKD')).toBeInTheDocument()
    expect(formatTwoDecimalValue('-44.67161040787623066104078759')).toBe('-44.67')
    expect(formatTwoDecimalValue('9007199254740993.125')).toBe('9,007,199,254,740,993.13')
  })

  it('uses list selection only to emphasize a goal without removing other series', () => {
    render(<GoalsPage />)

    const trip = screen.getByRole('button', { name: /Japan trip/ })
    fireEvent.click(trip)
    expect(trip).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getAllByText('Savings rate').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Liquidity coverage').length).toBeGreaterThan(0)
  })
})

describe('Goal performance data', () => {
  it('keeps every enabled factor and funding target in the list model', () => {
    const rows = buildGoalBaselineRows([emergencyGoal, fundingGoal])
    expect(rows.map((row) => row.id)).toEqual([
      'goal-emergency:goal-emergency-factor',
      'goal-trip:funding',
    ])
  })

  it('normalizes heterogeneous factors into one direction-aware attainment index', () => {
    expect(normalizeGoalAttainment('5', '0', '10', 'at_least')).toBe(50)
    expect(normalizeGoalAttainment('2', '4', '1', 'at_most')).toBeCloseTo(66.6667, 4)

    const model = buildIndexedGoalChartModel(
      [emergencyGoal, runwayGoal],
      series,
      '2025-09-01',
      '2026-08-09'
    )
    expect(model.series.map((item) => item.label)).toEqual(['Savings rate', 'Liquidity coverage'])
    const latest = model.rows.at(-1)
    expect(latest?.[model.series[0].dataKey]).toBe(54.45)
    expect(latest?.[model.series[1].dataKey]).toBe(156.25)
  })

  it('adds funding-only goals as an indexed series with MoneyParts-compatible raw decimals', () => {
    const model = buildIndexedGoalChartModel([fundingGoal], [], '2025-09-01', '2026-08-09')
    expect(model.series).toHaveLength(1)
    expect(model.series[0]).toMatchObject({ label: 'Funding progress', unit: 'HKD' })
    const latest = model.rows.at(-1)
    expect(latest?.[model.series[0].rawKey]).toBe('10000.125')
    expect(latest?.[model.series[0].healthyKey]).toBe('50000.555')
  })
})
