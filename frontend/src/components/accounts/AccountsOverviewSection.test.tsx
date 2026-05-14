import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AccountsOverviewSection } from './AccountsOverviewSection'

const apiMocks = vi.hoisted(() => ({
  useQuantDeepscan: vi.fn(),
}))

vi.mock('@/components/transactions/api', () => ({
  useQuantDeepscan: apiMocks.useQuantDeepscan,
}))

vi.mock('@/components/dashboard/NetWorthTrendChart', () => ({
  NetWorthTrendChart: () => <div data-testid="net-worth-trend-chart" />,
}))

describe('AccountsOverviewSection', () => {
  it('uses quant mom_change instead of recalculating trajectory percentage in the browser', () => {
    apiMocks.useQuantDeepscan.mockReturnValue({
      data: {
        metrics: {
          net_worth: {
            net_worth: 58345.55829,
            total_assets: 69615.23189,
            total_liabilities: 11269.6736,
            reporting_currency: 'HKD',
            mom_change: -13.5429,
            assets_breakdown: [],
          },
          monthly_snapshots: [
            { month: "Feb '26", net_worth: 39560.63829 },
            { month: "Mar '26", net_worth: 67484.99829 },
            { month: "Apr '26", net_worth: 58345.55829 },
          ],
        },
      },
      isLoading: false,
      isError: false,
    })

    render(
      <AccountsOverviewSection
        ledger={{ name: 'Primary Ledger', reporting_currency: 'HKD' } as never}
        accounts={[]}
      />
    )

    expect(screen.getByText(/MoM -13\.5%/)).toBeInTheDocument()
    expect(screen.queryByText(/\+47\.5%/)).not.toBeInTheDocument()
  })
})
