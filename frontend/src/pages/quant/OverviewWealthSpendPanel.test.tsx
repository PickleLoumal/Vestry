import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { OverviewWealthSpendPanel } from './OverviewWealthSpendPanel'

vi.mock('@/components/dashboard/NetWorthTrendChart', async () => {
  const actual = await vi.importActual<typeof import('@/components/dashboard/NetWorthTrendChart')>(
    '@/components/dashboard/NetWorthTrendChart'
  )
  return {
    ...actual,
    NetWorthTrendChart: () => <div data-testid="net-worth-trend-chart" />,
  }
})

describe('OverviewWealthSpendPanel', () => {
  it('uses the reporting currency symbol passed from the overview page', () => {
    render(
      <OverviewWealthSpendPanel
        cashFlow={[{ period: '2026-05', income: 0, expense: 1234, net: -1234 }]}
        monthlySnapshots={[
          { month: "Apr '26", net_worth: 9000 },
          { month: "May '26", net_worth: 10000 },
        ]}
        kpiWindow="quarter"
        periodAnchorDate={new Date('2026-05-14T00:00:00')}
        isLoading={false}
        baseCurrency="USD"
      />
    )

    expect(screen.getByText('US$10,000.00')).toBeInTheDocument()
    expect(screen.getByText('US$1,234.00')).toBeInTheDocument()
    expect(screen.queryByText(/HK\$/)).not.toBeInTheDocument()
  })
})
