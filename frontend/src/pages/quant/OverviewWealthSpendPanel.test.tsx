import type { MonthlySnapshot } from '@/shared/api/generated/model'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  OverviewSpendingPanel,
  OverviewWealthSpendPanel,
  OverviewWealthTrendPanel,
  dailySeriesCoversRange,
  deriveDailyNetWorthSnapshots,
  netWorthAsOfDate,
  resolveDailyNetWorthEndpoint,
} from './OverviewWealthSpendPanel'

const chartMock = vi.hoisted(
  (): {
    props: Record<string, unknown> | null
  } => ({
    props: null,
  })
)

const dataMocks = vi.hoisted(() => ({
  useTransactionCategoryBreakdown: vi.fn(),
  useTransactionSummary: vi.fn(),
}))

vi.mock('@/components/transactions/api', () => ({
  useTransactionCategoryBreakdown: dataMocks.useTransactionCategoryBreakdown,
  useTransactionSummary: dataMocks.useTransactionSummary,
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

vi.mock('@number-flow/react', () => ({
  default: ({
    value,
    locales,
    format,
    className,
  }: {
    value: number
    locales?: string | string[]
    format?: Intl.NumberFormatOptions
    className?: string
  }) => <span className={className}>{new Intl.NumberFormat(locales, format).format(value)}</span>,
  NumberFlowGroup: ({ children }: { children: ReactElement }) => <>{children}</>,
}))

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

function renderWithRouter(ui: ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>)
}

describe('OverviewWealthSpendPanel', () => {
  beforeEach(() => {
    chartMock.props = null
    dataMocks.useTransactionCategoryBreakdown.mockReturnValue({
      data: undefined,
      isLoading: false,
    })
    dataMocks.useTransactionSummary.mockReturnValue({
      data: { income: 0, expense: 1234, balance: 0, entries: 0 },
      isPending: false,
    })
  })

  it('uses the reporting currency code passed from the overview page', () => {
    renderWithRouter(
      <OverviewWealthSpendPanel
        monthlySnapshots={[monthlySnapshot("Apr '26", 9000), monthlySnapshot("May '26", 10000)]}
        startDate="2026-04-01"
        endDate="2026-05-14"
        isLoading={false}
        baseCurrency="USD"
      />
    )

    expect(screen.getByLabelText('10,000.00 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('1,234.00 USD')).toBeInTheDocument()
    expect(screen.queryByText(/HKD/)).not.toBeInTheDocument()
  })

  it('loads top categories via category-breakdown for the page date range', () => {
    dataMocks.useTransactionCategoryBreakdown.mockReturnValue({
      data: {
        items: [
          {
            category: 'Food',
            category_path: 'Food',
            category_name: 'Food',
            category_icon_key: null,
            amount: 4200,
            entries: 12,
          },
          {
            category: 'Transport',
            category_path: 'Transport',
            category_name: 'Transport',
            category_icon_key: null,
            amount: 1800,
            entries: 8,
          },
        ],
        total: 2,
        currency: 'HKD',
      },
      isLoading: false,
    })
    dataMocks.useTransactionSummary.mockReturnValue({
      data: { income: 0, expense: 6000, balance: 0, entries: 0 },
      isPending: false,
    })

    renderWithRouter(
      <OverviewSpendingPanel
        startDate="2026-04-01"
        endDate="2026-05-14"
        isLoading={false}
        baseCurrency="HKD"
      />
    )

    expect(dataMocks.useTransactionCategoryBreakdown).toHaveBeenCalledWith(
      expect.objectContaining({
        startDate: '2026-04-01',
        endDate: '2026-05-14',
        enabled: true,
      })
    )
    expect(screen.getByText('Food')).toBeInTheDocument()
    expect(screen.getByText('Transport')).toBeInTheDocument()
    expect(screen.getByLabelText('4,200.00 HKD')).toBeInTheDocument()
    expect(screen.queryByText(/monthly cycle/i)).not.toBeInTheDocument()
  })

  it('shows the net worth period change inline with a date range', () => {
    renderWithRouter(
      <OverviewWealthSpendPanel
        monthlySnapshots={[monthlySnapshot("Feb '26", 92943), monthlySnapshot("Jul '26", 75936.44)]}
        startDate="2026-02-01"
        endDate="2026-07-31"
        isLoading={false}
        baseCurrency="HKD"
      />
    )

    expect(screen.getByLabelText('-17,006.56 HKD')).toBeInTheDocument()
    expect(screen.queryByText(/As of/)).not.toBeInTheDocument()
    expect(
      screen.queryByRole('tablist', { name: /net worth trend range/i })
    ).not.toBeInTheDocument()
    expect(chartMock.props).toMatchObject({
      period: 'all',
      showPeriodSelector: false,
      granularity: 'month',
    })
  })

  it('switches the trend chart to the monthly expense series from cash_flow', async () => {
    const user = userEvent.setup()
    renderWithRouter(
      <OverviewWealthTrendPanel
        monthlySnapshots={[monthlySnapshot("Apr '26", 9000), monthlySnapshot("May '26", 10000)]}
        cashFlow={[
          { period: '2026-04', income: 30000, expense: 8000, net: 22000 },
          { period: '2026-05', income: 31000, expense: 9500, net: 21500 },
        ]}
        startDate="2026-04-01"
        endDate="2026-05-31"
        isLoading={false}
        baseCurrency="HKD"
      />
    )

    await user.click(screen.getByRole('tab', { name: 'Expenses' }))

    expect(screen.getByText('Expenses trend')).toBeInTheDocument()
    // Flow hero is the period sum (not the last bucket); no start→end delta.
    expect(screen.getByLabelText('17,500.00 HKD')).toBeInTheDocument()
    expect(screen.queryByText(/No change in this range/i)).not.toBeInTheDocument()
    expect(chartMock.props).toMatchObject({
      tooltipValueLabel: 'Expenses',
      baselineValue: null,
    })
    expect((chartMock.props?.data as MonthlySnapshot[]).map((row) => row.net_worth)).toEqual([
      8000, 9500,
    ])

    await user.click(screen.getByRole('tab', { name: 'Income' }))
    expect(screen.getByText('Income trend')).toBeInTheDocument()
    expect(screen.getByLabelText('61,000.00 HKD')).toBeInTheDocument()
    expect((chartMock.props?.data as MonthlySnapshot[]).map((row) => row.net_worth)).toEqual([
      30000, 31000,
    ])
  })

  it('treats all-zero net worth, expense, and income ranges as empty trends', async () => {
    const user = userEvent.setup()
    renderWithRouter(
      <OverviewWealthTrendPanel
        monthlySnapshots={[monthlySnapshot("Jun '26", 0)]}
        cashFlow={[{ period: '2026-06', income: 0, expense: 0, net: 0 }]}
        expenseOverview1m={{ days: [] }}
        incomeOverview1m={{ days: [] }}
        startDate="2026-06-01"
        endDate="2026-06-30"
        isLoading={false}
        baseCurrency="CNY"
      />
    )

    expect(chartMock.props?.data).toEqual([])
    expect(screen.queryByText('P75')).not.toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Expenses' }))
    expect(chartMock.props?.data).toEqual([])
    expect(screen.queryByText('P75')).not.toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Income' }))
    expect(chartMock.props?.data).toEqual([])
    expect(screen.queryByText('P75')).not.toBeInTheDocument()
  })

  it('adds percentile rows to the net worth stats table', () => {
    renderWithRouter(
      <OverviewWealthTrendPanel
        monthlySnapshots={[
          monthlySnapshot("Jan '26", 10),
          monthlySnapshot("Feb '26", 20),
          monthlySnapshot("Mar '26", 30),
          monthlySnapshot("Apr '26", 40),
          monthlySnapshot("May '26", 50),
        ]}
        startDate="2026-01-01"
        endDate="2026-05-31"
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
    renderWithRouter(
      <OverviewWealthTrendPanel
        monthlySnapshots={[monthlySnapshot("Jun '26", 80000), monthlySnapshot("Jul '26", 90000)]}
        startDate="2026-06-01"
        endDate="2026-07-31"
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

describe('dailySeriesCoversRange', () => {
  it('requires the first and last day to span the page range', () => {
    const juneDays = [
      monthlySnapshot('2026-06-01', 100),
      monthlySnapshot('2026-06-15', 120),
      monthlySnapshot('2026-06-30', 140),
    ]
    expect(dailySeriesCoversRange(juneDays, '2026-06-01', '2026-06-30')).toBe(true)
    // Current-month overview filtered into last month → empty / partial.
    expect(dailySeriesCoversRange(juneDays.slice(1), '2026-06-01', '2026-06-30')).toBe(false)
    expect(dailySeriesCoversRange([], '2026-06-01', '2026-06-30')).toBe(false)
  })
})

describe('netWorthAsOfDate', () => {
  it('returns the month-end snapshot at or before the as-of date', () => {
    const rows = [
      monthlySnapshot("May '26", 70000),
      monthlySnapshot("Jun '26", 79945),
      monthlySnapshot("Jul '26", 81470),
    ]
    expect(netWorthAsOfDate(rows, '2026-06-30')).toBe(79945)
    expect(netWorthAsOfDate(rows, '2026-07-18')).toBe(81470)
    expect(netWorthAsOfDate(rows, '2026-04-30')).toBeNull()
  })
})

describe('resolveDailyNetWorthEndpoint', () => {
  const rows = [monthlySnapshot("Jun '26", 79945), monthlySnapshot("Jul '26", 81470)]

  it('prefers live net worth when the range ends today', () => {
    expect(
      resolveDailyNetWorthEndpoint({
        monthlySnapshots: rows,
        endDate: '2026-07-18',
        liveNetWorth: 81470.31,
        today: '2026-07-18',
      })
    ).toBe(81470.31)
  })

  it('uses the month-end snapshot for historical range ends', () => {
    expect(
      resolveDailyNetWorthEndpoint({
        monthlySnapshots: rows,
        endDate: '2026-06-30',
        liveNetWorth: 81470.31,
        today: '2026-07-18',
      })
    ).toBe(79945)
  })
})

describe('OverviewWealthTrendPanel daily last-month', () => {
  beforeEach(() => {
    chartMock.props = null
  })

  it('plots daily expense points when the overview window covers last month', async () => {
    const user = userEvent.setup()
    const juneDays = Array.from({ length: 30 }, (_, i) => {
      const day = String(i + 1).padStart(2, '0')
      return expenseDay(`2026-06-${day}`, 100 + i)
    })

    renderWithRouter(
      <OverviewWealthTrendPanel
        monthlySnapshots={[monthlySnapshot("Jun '26", 79945)]}
        cashFlow={[{ period: '2026-06', income: 32000, expense: 26052, net: 5948 }]}
        expenseOverview1m={{ days: juneDays }}
        incomeOverview1m={{
          days: juneDays.map((d) => incomeDay(d.date, 0)),
        }}
        startDate="2026-06-01"
        endDate="2026-06-30"
        isLoading={false}
        baseCurrency="HKD"
      />
    )

    await user.click(screen.getByRole('tab', { name: 'Expenses' }))

    expect(chartMock.props).toMatchObject({
      granularity: 'day',
      tooltipValueLabel: 'Expenses',
    })
    expect((chartMock.props?.data as MonthlySnapshot[]).length).toBe(30)
    expect((chartMock.props?.data as MonthlySnapshot[])[0]?.month).toBe('2026-06-01')
    expect((chartMock.props?.data as MonthlySnapshot[])[29]?.month).toBe('2026-06-30')
  })

  it('keeps a day line for 30d even when overview days only partially overlap', async () => {
    const user = userEvent.setup()
    renderWithRouter(
      <OverviewWealthTrendPanel
        monthlySnapshots={[monthlySnapshot("Jun '26", 79945), monthlySnapshot("Jul '26", 81470)]}
        cashFlow={[
          { period: '2026-06', income: 32000, expense: 26052, net: 5948 },
          { period: '2026-07', income: 10000, expense: 5000, net: 5000 },
        ]}
        liveNetWorth={81470}
        // Partial overview — page range still forces a full day axis.
        expenseOverview1m={{
          days: [expenseDay('2026-07-01', 10), expenseDay('2026-07-18', 20)],
        }}
        incomeOverview1m={{
          days: [incomeDay('2026-07-01', 0), incomeDay('2026-07-18', 0)],
        }}
        startDate="2026-06-19"
        endDate="2026-07-18"
        isLoading={false}
        baseCurrency="HKD"
      />
    )

    expect(chartMock.props).toMatchObject({ granularity: 'day' })
    expect((chartMock.props?.data as MonthlySnapshot[]).length).toBe(30)
    expect((chartMock.props?.data as MonthlySnapshot[])[0]?.month).toBe('2026-06-19')
    expect((chartMock.props?.data as MonthlySnapshot[])[29]?.month).toBe('2026-07-18')

    await user.click(screen.getByRole('tab', { name: 'Expenses' }))
    expect(chartMock.props).toMatchObject({ granularity: 'day' })
    expect((chartMock.props?.data as MonthlySnapshot[]).length).toBe(30)
  })
})
