import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NetWorthTrendChart } from './NetWorthTrendChart'

const chartSpy = vi.hoisted(() => ({
  lineProps: null as any,
}))

vi.mock('react-chartjs-2', () => ({
  Line: (props: any) => {
    chartSpy.lineProps = props
    return <div data-testid="net-worth-line-chart" />
  },
}))

describe('NetWorthTrendChart', () => {
  beforeEach(() => {
    chartSpy.lineProps = null
  })

  it('parses backend month labels without rendering Invalid Date ticks', () => {
    render(
      <NetWorthTrendChart
        data={[
          { month: "Apr '26", net_worth: 300 },
          { month: "Feb '26", net_worth: 100 },
          { month: "Mar '26", net_worth: 200 },
        ]}
        period="all"
        showPeriodSelector={false}
        baseCurrency="USD"
      />
    )

    expect(screen.getByTestId('net-worth-line-chart')).toBeInTheDocument()

    const labels = chartSpy.lineProps.data.labels as string[]
    const values = chartSpy.lineProps.data.datasets[0].data as number[]

    expect(labels).toHaveLength(3)
    expect(labels.every((label) => !/invalid date/i.test(String(label)))).toBe(true)
    expect(values).toEqual([100, 200, 300])

    const tooltipLabel = chartSpy.lineProps.options.plugins.tooltip.callbacks.label as (ctx: {
      raw: number
    }) => string
    expect(tooltipLabel({ raw: 1000 })).toContain('US$')
  })

  it('keeps chronological ordering for ISO-like month strings', () => {
    render(
      <NetWorthTrendChart
        data={[
          { month: '2026-03', net_worth: 30 },
          { month: '2026-01', net_worth: 10 },
          { month: '2026-02', net_worth: 20 },
        ]}
        period="all"
        showPeriodSelector={false}
      />
    )

    const values = chartSpy.lineProps.data.datasets[0].data as number[]
    expect(values).toEqual([10, 20, 30])
  })
})
