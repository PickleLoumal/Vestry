import type { TrendChartPoint } from '@/components/dashboard/NetWorthTrendChart'
import type { QuantOverviewMetricComparison } from '@/shared/api/generated/model/quantOverviewMetricComparison'
import type { QuantOverviewPeriodResponse } from '@/shared/api/generated/model/quantOverviewPeriodResponse'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  OverviewSpendingPanel,
  OverviewWealthSpendPanel,
  OverviewWealthTrendPanel,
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
  useTransactionsList: vi.fn(),
}))

vi.mock('@/components/transactions/api', () => ({
  useTransactionCategoryBreakdown: dataMocks.useTransactionCategoryBreakdown,
  useTransactionsList: dataMocks.useTransactionsList,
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

function comparison(
  current: number,
  baseline: number,
  options: {
    percentage?: number | null
    reason?: 'zero_baseline' | 'crosses_zero' | null
    basis?: 'range_start' | 'prior_period'
  } = {}
): QuantOverviewMetricComparison {
  const percentage = options.percentage === undefined ? 10 : options.percentage
  return {
    current,
    baseline,
    absolute_change: current - baseline,
    percentage_change: percentage,
    percentage_state: percentage == null ? 'unavailable' : 'available',
    percentage_unavailable_reason: options.reason ?? null,
    basis: options.basis ?? 'range_start',
  }
}

function periodFixture(
  overrides: Partial<QuantOverviewPeriodResponse> = {}
): QuantOverviewPeriodResponse {
  return {
    start_date: '2026-01-30',
    end_date: '2026-07-30',
    previous_start_date: '2025-07-30',
    previous_end_date: '2026-01-29',
    reporting_currency: 'HKD',
    position_granularity: 'month',
    flow_granularity: 'month',
    positions: [
      { date: '2026-01-30', net_worth: -5092.46, liquid_assets: 1120 },
      { date: '2026-02-28', net_worth: 91648.1, liquid_assets: 95000 },
      { date: '2026-03-31', net_worth: 84831.8, liquid_assets: 91000 },
      { date: '2026-04-30', net_worth: 90104.93, liquid_assets: 96000 },
      { date: '2026-05-31', net_worth: 76515.82, liquid_assets: 83000 },
      { date: '2026-06-30', net_worth: 82496.54, liquid_assets: 90000 },
      { date: '2026-07-30', net_worth: 93144.81, liquid_assets: 102269.6 },
    ],
    flows: [
      {
        start_date: '2026-01-30',
        end_date: '2026-01-31',
        income: 1500,
        expense: 980,
        is_partial: true,
      },
      {
        start_date: '2026-02-01',
        end_date: '2026-02-28',
        income: 30000,
        expense: 25000,
        is_partial: false,
      },
      {
        start_date: '2026-07-01',
        end_date: '2026-07-30',
        income: 32338.66,
        expense: 31916,
        is_partial: true,
      },
    ],
    net_worth: comparison(93144.81, -5092.46, {
      percentage: null,
      reason: 'crosses_zero',
    }),
    liquid_assets: comparison(102269.6, 1120, { percentage: 9029.43 }),
    income: comparison(220330.34, 23331.23, {
      percentage: 844.36,
      basis: 'prior_period',
    }),
    expense: comparison(202863.14, 18432.51, {
      percentage: 1000.57,
      basis: 'prior_period',
    }),
    ...overrides,
  }
}

function renderWithRouter(ui: ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { enabled: false, retry: false } },
  })
  return render(
    <MemoryRouter>
      <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>
    </MemoryRouter>
  )
}

describe('Overview period panels', () => {
  beforeEach(() => {
    chartMock.props = null
    dataMocks.useTransactionsList.mockReturnValue({
      data: { transactions: [], total: 0, page: 1, limit: 5 },
      isLoading: false,
      isError: false,
    })
    dataMocks.useTransactionCategoryBreakdown.mockReturnValue({
      data: undefined,
      isLoading: false,
    })
  })

  it('plots actual position dates and refuses a cross-zero percentage', () => {
    const period = periodFixture()
    renderWithRouter(
      <OverviewWealthTrendPanel period={period} isLoading={false} baseCurrency="HKD" />
    )

    expect(screen.getByLabelText('93,144.81 HKD')).toBeInTheDocument()
    expect(screen.getByText('crossed zero')).toBeInTheDocument()
    expect(chartMock.props).toMatchObject({
      period: 'all',
      showPeriodSelector: false,
      granularity: 'month',
    })
    expect(
      (chartMock.props?.data as TrendChartPoint[]).map((row) => [row.date, row.value])
    ).toEqual(period.positions.map((point) => [point.date, point.net_worth]))
  })

  it('uses the same exact clipped flow buckets and period totals for both flow tabs', async () => {
    const user = userEvent.setup()
    const period = periodFixture()
    renderWithRouter(
      <OverviewWealthTrendPanel period={period} isLoading={false} baseCurrency="HKD" />
    )

    await user.click(screen.getByRole('tab', { name: 'Expenses' }))
    expect(screen.getByLabelText('202,863.14 HKD')).toBeInTheDocument()
    expect((chartMock.props?.data as TrendChartPoint[]).map((row) => row.value)).toEqual(
      period.flows.map((bucket) => bucket.expense)
    )

    await user.click(screen.getByRole('tab', { name: 'Income' }))
    expect(screen.getByLabelText('220,330.34 HKD')).toBeInTheDocument()
    expect((chartMock.props?.data as TrendChartPoint[]).map((row) => row.value)).toEqual(
      period.flows.map((bucket) => bucket.income)
    )
  })

  it('renders cash as a fixed detail metric without the overview toggle', () => {
    const period = periodFixture()
    renderWithRouter(
      <OverviewWealthTrendPanel
        period={period}
        isLoading={false}
        baseCurrency="HKD"
        metric="cash"
        showMetricToggle={false}
      />
    )

    expect(screen.getByText('Cash trend')).toBeInTheDocument()
    expect(screen.getByLabelText('102,269.60 HKD')).toBeInTheDocument()
    expect(screen.queryByRole('tablist', { name: 'Trend metric' })).not.toBeInTheDocument()
    expect((chartMock.props?.data as TrendChartPoint[]).map((row) => row.value)).toEqual(
      period.positions.map((point) => point.liquid_assets)
    )
  })

  it('shows unavailable liquidity without plotting zero cash', () => {
    const period = periodFixture({
      positions: [{ date: '2026-07-30', net_worth: 93144.81, liquid_assets: null }],
      liquid_assets: {
        current: null,
        baseline: null,
        absolute_change: null,
        percentage_change: null,
        percentage_state: 'unavailable',
        percentage_unavailable_reason: 'missing_position',
        basis: 'range_start',
      },
    })
    renderWithRouter(
      <OverviewWealthTrendPanel
        period={period}
        isLoading={false}
        baseCurrency="HKD"
        metric="cash"
        showMetricToggle={false}
      />
    )
    expect(screen.getByLabelText('Liquidity unavailable')).toHaveTextContent('—')
    expect(chartMock.props?.data).toEqual([])
    expect(screen.queryByLabelText('0.00 HKD')).not.toBeInTheDocument()
  })

  it('uses the canonical expense total while category labels use the identical page range', () => {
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
        ],
        total: 1,
        currency: 'HKD',
      },
      isLoading: false,
    })

    renderWithRouter(
      <OverviewSpendingPanel
        period={periodFixture()}
        startDate="2026-01-30"
        endDate="2026-07-30"
        isLoading={false}
        baseCurrency="HKD"
      />
    )

    expect(dataMocks.useTransactionCategoryBreakdown).toHaveBeenCalledWith({
      startDate: '2026-01-30',
      endDate: '2026-07-30',
      enabled: true,
    })
    expect(screen.getByLabelText('202,863.14 HKD')).toBeInTheDocument()
    expect(screen.getByText('Food')).toBeInTheDocument()
    expect(screen.getByText('1,000.6%')).toBeInTheDocument()
  })

  it('keeps recent transactions out of the spending-only panel', () => {
    renderWithRouter(
      <OverviewSpendingPanel
        period={periodFixture()}
        startDate="2026-01-30"
        endDate="2026-07-30"
        isLoading={false}
        baseCurrency="HKD"
      />
    )

    const spendingSection = screen
      .getByRole('heading', { name: 'Current cycle spending' })
      .closest('section')
    expect(spendingSection).not.toBeNull()
    expect(within(spendingSection as HTMLElement).queryByText('No recent activity.')).toBeNull()
    expect(screen.queryByRole('heading', { name: 'Recent transactions' })).not.toBeInTheDocument()
  })

  it('uses the backend granularity without inferring it from month labels', () => {
    const period = periodFixture({
      start_date: '2026-07-01',
      position_granularity: 'day',
      flow_granularity: 'day',
      positions: [
        { date: '2026-07-01', net_worth: 90000, liquid_assets: 99000 },
        { date: '2026-07-30', net_worth: 93144.81, liquid_assets: 102269.6 },
      ],
    })

    renderWithRouter(
      <OverviewWealthSpendPanel
        timezone="Asia/Hong_Kong"
        period={period}
        startDate={period.start_date}
        endDate={period.end_date}
        isLoading={false}
        baseCurrency="USD"
      />
    )

    expect(chartMock.props).toMatchObject({ granularity: 'day' })
    expect(screen.getByLabelText('93,144.81 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('202,863.14 USD')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Recent transactions' })).toBeInTheDocument()
  })
})
