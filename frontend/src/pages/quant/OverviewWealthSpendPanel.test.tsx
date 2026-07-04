import type { MonthlySnapshot } from '@/shared/api/generated/model'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import {
  OverviewWealthSpendPanel,
  OverviewWealthTrendPanel,
  deriveDailyNetWorthSnapshots,
} from './OverviewWealthSpendPanel'

const chartMock = vi.hoisted(
  (): {
    props: Record<string, unknown> | null
  } => ({
    props: null,
  })
)

vi.mock('@/components/dashboard/NetWorthTrendChart', async () => {
  const actual = await vi.importActual<typeof import('@/components/dashboard/NetWorthTrendChart')>(
    '@/components/dashboard/NetWorthTrendChart'
  )
  return {
    ...actual,
    // biome-ignore lint/style/useNamingConvention: mocked React component export name.
    NetWorthTrendChart: (props: Record<string, unknown>) => {
      chartMock.props = props
      return <div data-testid="net-worth-trend-chart" />
    },
  }
})

function monthlySnapshot(month: string, netWorth: number): MonthlySnapshot {
  // biome-ignore lint/style/useNamingConvention: mirrors the generated MonthlySnapshot API field.
  return { month, net_worth: netWorth }
}

describe('OverviewWealthSpendPanel', () => {
  it('uses the reporting currency code passed from the overview page', () => {
    render(
      <OverviewWealthSpendPanel
        cashFlow={[{ period: '2026-05', income: 0, expense: 1234, net: -1234 }]}
        monthlySnapshots={[monthlySnapshot("Apr '26", 9000), monthlySnapshot("May '26", 10000)]}
        kpiWindow="quarter"
        periodAnchorDate={new Date('2026-05-14T00:00:00')}
        isLoading={false}
        baseCurrency="USD"
      />
    )

    expect(screen.getByLabelText('10,000.00 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('1,234.00 USD')).toBeInTheDocument()
    expect(screen.queryByText(/HKD/)).not.toBeInTheDocument()
  })

  it('shows the net worth period change inline with a date range', () => {
    render(
      <OverviewWealthSpendPanel
        cashFlow={[]}
        monthlySnapshots={[monthlySnapshot("Feb '26", 92943), monthlySnapshot("Jul '26", 75936.44)]}
        kpiWindow="month"
        periodAnchorDate={new Date('2026-07-03T00:00:00')}
        isLoading={false}
        baseCurrency="HKD"
      />
    )

    expect(screen.getByLabelText('-17,006.56 HKD')).toBeInTheDocument()
    expect(screen.getByText("Feb '26 - Jul '26")).toBeInTheDocument()
    expect(screen.queryByText(/As of/)).not.toBeInTheDocument()
  })

  it('adds percentile rows to the net worth stats table', () => {
    render(
      <OverviewWealthTrendPanel
        monthlySnapshots={[
          monthlySnapshot("Jan '26", 10),
          monthlySnapshot("Feb '26", 20),
          monthlySnapshot("Mar '26", 30),
          monthlySnapshot("Apr '26", 40),
          monthlySnapshot("May '26", 50),
        ]}
        isLoading={false}
        baseCurrency="USD"
      />
    )

    expect(screen.getByText('P70')).toBeInTheDocument()
    expect(screen.getByText('P75')).toBeInTheDocument()
    expect(screen.getByText('P90')).toBeInTheDocument()
    expect(screen.getByLabelText('38 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('46 USD')).toBeInTheDocument()
  })

  it('shows the resilience floor and formula inputs in the net worth stats table', () => {
    render(
      <OverviewWealthTrendPanel
        monthlySnapshots={[monthlySnapshot("Jun '26", 80000), monthlySnapshot("Jul '26", 90000)]}
        resilienceFloor={{
          value: 30200,
          currency: 'HKD',
          necessary_monthly_expense: 9000,
          target_months: 3,
          upcoming_deterministic_payments_30d: 1200,
          minimum_debt_service_30d: 2000,
          horizon_days: 30,
          as_of: '2026-07-04',
          method:
            'necessary_monthly_expense * target_months + upcoming_deterministic_payments_30d + minimum_debt_service_30d',
        }}
        isLoading={false}
        baseCurrency="HKD"
      />
    )

    expect(screen.getByText('Safety floor')).toBeInTheDocument()
    expect(screen.getByLabelText('30,200 HKD')).toBeInTheDocument()
    expect(screen.getByText('Necessary avg')).toBeInTheDocument()
    expect(screen.getByLabelText('9,000 HKD')).toBeInTheDocument()
    expect(screen.getByText('30d payments')).toBeInTheDocument()
    expect(screen.getByLabelText('1,200 HKD')).toBeInTheDocument()
    expect(screen.getByText('Min debt')).toBeInTheDocument()
    expect(screen.getByLabelText('2,000 HKD')).toBeInTheDocument()
    expect(screen.queryByText('Change')).not.toBeInTheDocument()
    expect(screen.queryByText('Target')).not.toBeInTheDocument()
    expect(screen.queryByText('3 mo')).not.toBeInTheDocument()
    expect(chartMock.props).toMatchObject({
      baselineValue: 30200,
      baselineLabel: 'Safety Floor 30,200 HKD',
      baselineTooltipLabel: 'Vs Safety Floor',
    })
  })
})

function expenseDay(date: string, expense: number) {
  // biome-ignore lint/style/useNamingConvention: mirrors the generated ExpenseOverviewDayPoint API field.
  return { date, expense, prior_period_expense: 0 }
}

function incomeDay(date: string, income: number) {
  // biome-ignore lint/style/useNamingConvention: mirrors the generated IncomeOverviewDayPoint API field.
  return { date, income, prior_period_income: 0 }
}

describe('deriveDailyNetWorthSnapshots', () => {
  it('walks backwards from the current net worth using daily income minus expense', () => {
    const snapshots = deriveDailyNetWorthSnapshots({
      currentNetWorth: 10000,
      expenseOverview1m: {
        days: [
          expenseDay('2026-07-01', 100),
          expenseDay('2026-07-02', 50),
          expenseDay('2026-07-03', 0),
        ],
      },
      incomeOverview1m: {
        days: [incomeDay('2026-07-02', 500), incomeDay('2026-07-03', 0)],
      },
      anchorIsoDate: '2026-07-03',
    })

    // Day 3 net 0 → stays 10,000; day 2 net +450 → day 1 closes at 9,550;
    // day 1 net −100 only affects the (not rendered) day-0 value.
    expect(snapshots.map((row) => [row.month, row.net_worth])).toEqual([
      ['2026-07-01', 9550],
      ['2026-07-02', 10000],
      ['2026-07-03', 10000],
    ])
  })

  it('drops days after the anchor date and handles missing data', () => {
    const snapshots = deriveDailyNetWorthSnapshots({
      currentNetWorth: 5000,
      expenseOverview1m: {
        days: [expenseDay('2026-07-02', 40), expenseDay('2026-07-15', 0)],
      },
      incomeOverview1m: null,
      anchorIsoDate: '2026-07-03',
    })

    expect(snapshots.map((row) => row.month)).toEqual(['2026-07-02'])
    expect(snapshots[0].net_worth).toBe(5000)

    expect(
      deriveDailyNetWorthSnapshots({
        currentNetWorth: null,
        expenseOverview1m: { days: [] },
      })
    ).toEqual([])
  })
})
