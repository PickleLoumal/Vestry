import { render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  NET_WORTH_DOWN_COLOR,
  NET_WORTH_UP_COLOR,
  NetWorthTrendChart,
  compareMonthlySnapshots,
  filterSnapshotsByPeriod,
} from './NetWorthTrendChart'

type MockProps = Record<string, unknown> & { children?: ReactNode }

const chartSpy = vi.hoisted(
  (): {
    areaChartProps: MockProps | null
    baselineProps: MockProps | null
    chromeProps: MockProps | null
    tooltipProps: MockProps | null
    xAxisProps: MockProps | null
  } => ({
    areaChartProps: null,
    baselineProps: null,
    chromeProps: null,
    tooltipProps: null,
    xAxisProps: null,
  })
)

vi.mock('@/components/charts/area-chart', () => ({
  // biome-ignore lint/style/useNamingConvention: mocked export keeps the component API name.
  AreaChart: (props: MockProps) => {
    chartSpy.areaChartProps = props
    return <div data-testid="net-worth-area-chart">{props.children}</div>
  },
}))

vi.mock('@/components/charts/baseline-delta', () => ({
  // biome-ignore lint/style/useNamingConvention: mocked export keeps the component API name.
  BaselineDeltaSeries: (props: MockProps) => {
    chartSpy.baselineProps = props
    return <div data-testid="net-worth-baseline-series" />
  },
  // biome-ignore lint/style/useNamingConvention: mocked export keeps the component API name.
  BaselineDeltaChrome: (props: MockProps) => {
    chartSpy.chromeProps = props
    return <div data-testid="net-worth-baseline-chrome" />
  },
}))

vi.mock('@/components/charts/x-axis', () => ({
  // biome-ignore lint/style/useNamingConvention: mocked export keeps the component API name.
  XAxis: (props: MockProps) => {
    chartSpy.xAxisProps = props
    return <div data-testid="net-worth-x-axis" />
  },
}))

vi.mock('@/components/charts/tooltip', () => ({
  // biome-ignore lint/style/useNamingConvention: mocked export keeps the component API name.
  ChartTooltip: (props: MockProps) => {
    chartSpy.tooltipProps = props
    return <div data-testid="net-worth-tooltip" />
  },
}))

function snapshot(month: string, netWorth: number) {
  return {
    month,
    // biome-ignore lint/style/useNamingConvention: mirrors the generated MonthlySnapshot API field.
    net_worth: netWorth,
  }
}

describe('NetWorthTrendChart', () => {
  beforeEach(() => {
    chartSpy.areaChartProps = null
    chartSpy.baselineProps = null
    chartSpy.chromeProps = null
    chartSpy.xAxisProps = null
    chartSpy.tooltipProps = null
  })

  it('feeds chronologically sorted Date points with baseline deltas', () => {
    render(
      <NetWorthTrendChart
        data={[snapshot("Apr '26", 300), snapshot("Feb '26", 100), snapshot("Mar '26", 200)]}
        period="all"
        showPeriodSelector={false}
        baseCurrency="USD"
      />
    )

    expect(screen.getByTestId('net-worth-area-chart')).toBeInTheDocument()
    expect(chartSpy.areaChartProps?.xDataKey).toBe('date')

    const points = chartSpy.areaChartProps?.data as Array<{
      date: Date
      netWorth: number
      delta: number
    }>
    expect(points.map((point) => point.netWorth)).toEqual([100, 200, 300])
    expect(points.map((point) => point.delta)).toEqual([-150, -50, 50])
    expect(points.every((point) => point.date instanceof Date)).toBe(true)
    expect(points.every((point) => !Number.isNaN(point.date.getTime()))).toBe(true)

    const rows = chartSpy.tooltipProps?.rows as (point: Record<string, unknown>) => unknown[]
    expect(rows(points[2])).toEqual([
      {
        color: NET_WORTH_UP_COLOR,
        label: 'Net worth',
        value: '300 USD',
      },
      {
        color: 'var(--chart-foreground-muted, #a1a1aa)',
        label: 'Vs P75',
        value: '+50 USD',
      },
    ])
  })

  it('composes a baseline-delta series with split trend colors', () => {
    render(
      <NetWorthTrendChart
        data={[snapshot('2026-03', 30), snapshot('2026-01', 10), snapshot('2026-02', 20)]}
        period="all"
        showPeriodSelector={false}
        variant="overview"
      />
    )

    expect(chartSpy.baselineProps).toMatchObject({
      dataKey: 'delta',
      upColor: NET_WORTH_UP_COLOR,
      downColor: NET_WORTH_DOWN_COLOR,
    })
    expect(chartSpy.chromeProps).toMatchObject({
      baselineValue: 25,
      showVerticalGrid: true,
    })
    expect(chartSpy.chromeProps?.baselineLabel).toContain('P75')
    expect(chartSpy.xAxisProps).toEqual({ tickMode: 'nice' })
    expect(chartSpy.areaChartProps?.margin).toEqual({ top: 8, right: 0, bottom: 40, left: 0 })
    expect(typeof chartSpy.areaChartProps?.dateFormatter).toBe('function')
    expect(Object.keys(chartSpy.tooltipProps ?? {}).sort()).toEqual(['dotColor', 'rows'])
  })

  it('uses an explicit safety floor baseline when provided', () => {
    render(
      <NetWorthTrendChart
        data={[snapshot('2026-01', 100), snapshot('2026-02', 200), snapshot('2026-03', 300)]}
        period="all"
        showPeriodSelector={false}
        baseCurrency="USD"
        baselineValue={180}
        baselineLabel="Safety Floor 180 USD"
        baselineTooltipLabel="Vs Safety Floor"
      />
    )

    const points = chartSpy.areaChartProps?.data as Array<{
      netWorth: number
      delta: number
    }>
    expect(points.map((point) => point.delta)).toEqual([-80, 20, 120])
    expect(chartSpy.chromeProps).toMatchObject({
      baselineValue: 180,
      baselineLabel: 'Safety Floor 180 USD',
    })

    const rows = chartSpy.tooltipProps?.rows as (point: Record<string, unknown>) => unknown[]
    expect(rows(points[1])).toContainEqual({
      color: 'var(--chart-foreground-muted, #a1a1aa)',
      label: 'Vs Safety Floor',
      value: '+20 USD',
    })
  })

  it('colors the tooltip dot by delta sign', () => {
    render(
      <NetWorthTrendChart
        data={[snapshot('2026-01', 100), snapshot('2026-02', 80)]}
        period="all"
        showPeriodSelector={false}
      />
    )

    const dotColor = chartSpy.tooltipProps?.dotColor as (point: Record<string, unknown>) => string
    expect(dotColor({ delta: -20 })).toBe(NET_WORTH_DOWN_COLOR)
    expect(dotColor({ delta: 0 })).toBe(NET_WORTH_UP_COLOR)
  })

  it('exposes the same chronological sorter for display month labels', () => {
    const sorted = [
      snapshot("Apr '26", 90500),
      snapshot("Dec '25", 72000),
      snapshot("May '26", 81070),
      snapshot("Mar '26", 83800),
    ].sort(compareMonthlySnapshots)

    expect(sorted.map((row) => row.month)).toEqual(["Dec '25", "Mar '26", "Apr '26", "May '26"])
  })

  it('uses daily data as-is with day axis labels when granularity is day', () => {
    render(
      <NetWorthTrendChart
        data={[
          snapshot('2026-07-03', 300),
          snapshot('2026-07-01', 100),
          snapshot('2026-07-02', 200),
        ]}
        period="1m"
        granularity="day"
        showPeriodSelector={false}
        baseCurrency="USD"
      />
    )

    const points = chartSpy.areaChartProps?.data as Array<{ date: Date; netWorth: number }>
    expect(points.map((point) => point.netWorth)).toEqual([100, 200, 300])

    const dateFormatter = chartSpy.areaChartProps?.dateFormatter as (date: Date) => string
    expect(dateFormatter(new Date(Date.UTC(2026, 6, 3)))).toBe('Jul 3')
  })

  it('sorts before slicing when filtering snapshots by period', () => {
    const filtered = filterSnapshotsByPeriod(
      [
        snapshot("May '26", 500),
        snapshot("Jan '26", 100),
        snapshot("Apr '26", 400),
        snapshot("Feb '26", 200),
        snapshot("Mar '26", 300),
      ],
      '3m'
    )

    expect(filtered.map((row) => row.month)).toEqual(["Mar '26", "Apr '26", "May '26"])
  })
})
