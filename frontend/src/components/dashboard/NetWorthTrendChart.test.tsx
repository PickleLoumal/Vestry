import { render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NetWorthTrendChart, compareMonthlySnapshots } from './NetWorthTrendChart'

type MockProps = Record<string, unknown> & { children?: ReactNode }

const chartSpy = vi.hoisted(
  (): {
    areaChartProps: MockProps | null
    areaProps: MockProps | null
    gridProps: MockProps | null
    tooltipProps: MockProps | null
    xAxisProps: MockProps | null
  } => ({
    areaChartProps: null,
    areaProps: null,
    gridProps: null,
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
  // biome-ignore lint/style/useNamingConvention: mocked export keeps the component API name.
  Area: (props: MockProps) => {
    chartSpy.areaProps = props
    return <div data-testid="net-worth-area" />
  },
}))

vi.mock('@/components/charts/grid', () => ({
  // biome-ignore lint/style/useNamingConvention: mocked export keeps the component API name.
  Grid: (props: MockProps) => {
    chartSpy.gridProps = props
    return <div data-testid="net-worth-grid" />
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
    chartSpy.areaProps = null
    chartSpy.gridProps = null
    chartSpy.xAxisProps = null
    chartSpy.tooltipProps = null
  })

  it('feeds Bklit area chart chronologically sorted Date points', () => {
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

    const points = chartSpy.areaChartProps?.data as Array<{ date: Date; netWorth: number }>
    expect(points.map((point) => point.netWorth)).toEqual([100, 200, 300])
    expect(points.every((point) => point.date instanceof Date)).toBe(true)
    expect(points.every((point) => !Number.isNaN(point.date.getTime()))).toBe(true)

    const rows = chartSpy.tooltipProps?.rows as (point: Record<string, unknown>) => unknown[]
    expect(rows(points[0])).toEqual([
      {
        color: 'var(--chart-line-primary)',
        label: 'Net worth',
        value: expect.stringContaining('US$'),
      },
    ])
  })

  it('keeps native Bklit chart composition without style overrides', () => {
    render(
      <NetWorthTrendChart
        data={[snapshot('2026-03', 30), snapshot('2026-01', 10), snapshot('2026-02', 20)]}
        period="all"
        showPeriodSelector={false}
        variant="overview"
      />
    )

    expect(chartSpy.gridProps).toEqual({ horizontal: true })
    expect(chartSpy.areaProps).toEqual({ dataKey: 'netWorth' })
    expect(chartSpy.areaChartProps?.style).toEqual({
      '--chart-line-primary': 'oklch(0.72 0.15 152)',
    })
    expect(chartSpy.xAxisProps).toEqual({})
    expect(Object.keys(chartSpy.tooltipProps ?? {})).toEqual(['rows'])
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
})
