import {
  AllocationIcon,
  BurnIcon,
  NetWorthIcon,
  RiskIcon,
  RunwayIcon,
  SavingsIcon,
} from '@/components/ui/Icons'
import type { QuantReport } from '@/shared/api'
import { ArcElement, Chart as ChartJS, Legend, Tooltip } from 'chart.js'
import { motion } from 'framer-motion'
import { useMemo } from 'react'
import { Doughnut } from 'react-chartjs-2'
import { FinancialValue } from './utils'

// Register Chart.js components
ChartJS.register(ArcElement, Tooltip, Legend)

interface WealthSidebarProps {
  quantMetrics: QuantReport['metrics'] | null
}

export const WealthSidebar = ({ quantMetrics }: WealthSidebarProps) => {
  // Extract values from SSOT (QuantMetrics)
  const netWorth = quantMetrics?.net_worth
  const burnRate = quantMetrics?.burn_rate
  const runway = quantMetrics?.survival_runway

  const totalAssets = netWorth?.total_assets ?? null
  const totalLiabilities = netWorth?.total_liabilities ?? null
  const netWorthValue = netWorth?.net_worth ?? null
  const momChange = netWorth?.mom_change ?? null
  // Use actual monthly burn from runway (net loss) instead of historical mean
  const monthlyBurn = (runway as { monthly_burn?: number })?.monthly_burn ?? burnRate?.mean ?? null
  const savingsRate = quantMetrics?.savings_rate ?? null
  const runwayMonths = runway?.months ?? null
  const riskStatus = runway?.status ?? null

  // Calculate assets ratio for visualization bar
  const assetsRatio =
    totalAssets !== null && totalLiabilities !== null && totalAssets + totalLiabilities > 0
      ? Math.min(100, Math.max(0, (totalAssets / (totalAssets + totalLiabilities)) * 100))
      : 50

  // Group assets by category for allocation display
  const assetsBreakdown = netWorth?.assets_breakdown ?? []
  const totalAssetsForAlloc = assetsBreakdown.reduce((sum, item) => sum + item.value, 0)

  // Simple categorization based on account names
  const categorizeAsset = (name: string): 'cash' | 'invest' | 'fixed' => {
    const lower = name.toLowerCase()
    if (
      lower.includes('saving') ||
      lower.includes('checking') ||
      lower.includes('cash') ||
      lower.includes('bank')
    ) {
      return 'cash'
    }
    if (
      lower.includes('stock') ||
      lower.includes('invest') ||
      lower.includes('broker') ||
      lower.includes('etf') ||
      lower.includes('fund')
    ) {
      return 'invest'
    }
    return 'fixed'
  }

  const allocationByCategory = assetsBreakdown.reduce(
    (acc, item) => {
      const category = categorizeAsset(item.name)
      acc[category] = (acc[category] || 0) + item.value
      return acc
    },
    {} as Record<string, number>
  )

  const cashPct =
    totalAssetsForAlloc > 0 ? ((allocationByCategory.cash || 0) / totalAssetsForAlloc) * 100 : 0
  const investPct =
    totalAssetsForAlloc > 0 ? ((allocationByCategory.invest || 0) / totalAssetsForAlloc) * 100 : 0
  const fixedPct =
    totalAssetsForAlloc > 0 ? ((allocationByCategory.fixed || 0) / totalAssetsForAlloc) * 100 : 0

  // Group assets by category for detailed breakdown
  const assetsByCategory = assetsBreakdown.reduce(
    (acc, item) => {
      const category = categorizeAsset(item.name)
      if (!acc[category]) acc[category] = []
      acc[category].push(item)
      return acc
    },
    {} as Record<string, typeof assetsBreakdown>
  )

  // Format runway display
  const formatRunwayValue = (months: number | string | null): string => {
    if (months === null) return '— —'
    if (
      months === 'Infinity' ||
      months === Number.POSITIVE_INFINITY ||
      (typeof months === 'number' && months >= 999)
    ) {
      return '∞'
    }
    return typeof months === 'number' ? months.toFixed(1) : String(months)
  }

  // Map status to risk display
  const getRiskDisplay = (status: string | null): { text: string; color: string; bg: string } => {
    switch (status) {
      case 'Safe':
        return { text: 'Low Risk', color: 'text-emerald-600', bg: 'bg-emerald-50' }
      case 'Warning':
        return { text: 'Medium Risk', color: 'text-amber-600', bg: 'bg-amber-50' }
      case 'Critical':
        return { text: 'High Risk', color: 'text-red-600', bg: 'bg-red-50' }
      default:
        return { text: '— —', color: 'text-zinc-400', bg: 'bg-zinc-50' }
    }
  }

  const riskDisplay = getRiskDisplay(riskStatus)

  // Doughnut chart data for Asset Allocation
  const doughnutData = useMemo(
    () => ({
      labels: ['Cash', 'Investments', 'Fixed Assets'],
      datasets: [
        {
          data: [
            allocationByCategory.cash || 0,
            allocationByCategory.invest || 0,
            allocationByCategory.fixed || 0,
          ],
          backgroundColor: [
            '#18181b', // zinc-900
            '#71717a', // zinc-500
            '#d4d4d8', // zinc-300
          ],
          borderColor: '#ffffff',
          borderWidth: 2,
          cutout: '85%',
          borderRadius: 0,
          spacing: 0,
        },
      ],
    }),
    [allocationByCategory]
  )

  const doughnutOptions = useMemo(
    () => ({
      responsive: true,
      maintainAspectRatio: true,
      plugins: {
        legend: { display: false },
        tooltip: {
          enabled: false, // Remove heavy tooltip
        },
      },
      animation: { duration: 600 },
    }),
    []
  )

  return (
    <div className="w-full h-full bg-white border-l border-zinc-100 overflow-y-auto scrollbar-hide">
      <div className="p-10 space-y-16">
        {/* Group 1: Capital Structure */}
        <section className="space-y-8">
          <div className="flex flex-col gap-3">
            <div className="flex items-center gap-2 text-zinc-500">
              <NetWorthIcon className="w-3 h-3" />
              <span className="text-[11px] font-medium">Net Worth</span>
            </div>
            <div className="flex items-baseline justify-between">
              <div className="text-4xl font-medium tracking-tighter text-zinc-900 tabular-nums">
                <FinancialValue value={netWorthValue} />
              </div>
              {momChange !== null && (
                <div
                  className={`flex items-center gap-1.5 text-[11px] font-medium tabular-nums ${
                    momChange >= 0 ? 'text-emerald-600' : 'text-rose-600'
                  }`}
                >
                  {momChange >= 0 ? '+' : '-'}
                  {Math.abs(momChange).toFixed(1)}%
                </div>
              )}
            </div>
          </div>

          {/* Assets vs Debt Bar */}
          <div className="space-y-3">
            <div className="w-full h-px flex bg-zinc-100">
              <motion.div
                initial={{ width: 0 }}
                animate={{ width: `${assetsRatio}%` }}
                transition={{ duration: 1.2, ease: [0.23, 1, 0.32, 1] }}
                className="h-full bg-zinc-900"
              />
            </div>
            <div className="flex justify-between items-start">
              <div className="flex flex-col gap-1">
                <span className="text-[11px] font-medium text-zinc-500">Assets</span>
                <span className="text-xs text-zinc-900 tabular-nums font-normal">
                  <FinancialValue value={totalAssets} />
                </span>
              </div>
              <div className="flex flex-col items-end gap-1">
                <span className="text-[11px] font-medium text-zinc-500">Liabilities</span>
                <span className="text-xs text-zinc-500 tabular-nums font-normal">
                  <FinancialValue value={totalLiabilities} />
                </span>
              </div>
            </div>
          </div>
        </section>

        {/* Group 2: Performance Metrics Grid */}
        <section className="pt-10 border-t border-zinc-50 grid grid-cols-2 gap-x-10 gap-y-12">
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-zinc-500">
              <BurnIcon className="w-3 h-3" />
              <span className="text-[11px] font-medium">Burn</span>
            </div>
            <div className="text-lg text-zinc-900 tabular-nums font-medium tracking-tight">
              <FinancialValue value={monthlyBurn} />
            </div>
          </div>
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-zinc-500">
              <SavingsIcon className="w-3 h-3" />
              <span className="text-[11px] font-medium">Savings</span>
            </div>
            <div
              className={`text-lg tabular-nums font-medium tracking-tight ${savingsRate !== null && savingsRate < 0 ? 'text-rose-600' : 'text-zinc-900'}`}
            >
              {savingsRate !== null ? `${savingsRate.toFixed(1)}%` : '— —'}
            </div>
          </div>
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-zinc-500">
              <RunwayIcon className="w-3 h-3" />
              <span className="text-[11px] font-medium">Runway (3-mo)</span>
            </div>
            <div className="text-lg text-zinc-900 tabular-nums font-medium tracking-tight flex items-baseline gap-1">
              {formatRunwayValue(runwayMonths)}
              <span className="text-[11px] text-zinc-500 font-medium">MO</span>
            </div>
          </div>
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-zinc-500">
              <RiskIcon className="w-3 h-3" />
              <span className="text-[11px] font-medium">Risk</span>
            </div>
            <div
              className={`flex items-center gap-1.5 text-[11px] font-medium ${riskDisplay.color}`}
            >
              <div
                className={`w-1.5 h-1.5 rounded-full ${riskDisplay.color.replace('text', 'bg')}`}
              />
              {riskDisplay.text}
            </div>
          </div>
        </section>

        {/* Asset Allocation with Doughnut Chart */}
        <section className="pt-10 border-t border-zinc-50 space-y-10">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-zinc-500">
              <AllocationIcon className="w-3 h-3" />
              <span className="text-[11px] font-medium">Allocation</span>
            </div>
          </div>

          <div className="flex items-center gap-10">
            {/* Doughnut Chart */}
            <div className="w-28 h-28 shrink-0 relative">
              <Doughnut data={doughnutData} options={doughnutOptions} />
              <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                <span className="text-[10px] font-medium text-zinc-400">Total</span>
                <span className="text-[11px] text-zinc-500 tabular-nums font-normal">
                  {(totalAssetsForAlloc / 1000000).toFixed(1)}M
                </span>
              </div>
            </div>

            {/* Legend */}
            <div className="flex-1 space-y-3">
              <div className="flex items-center justify-between group cursor-default">
                <div className="flex items-center gap-2.5">
                  <div className="w-1.5 h-1.5 rounded-full bg-zinc-900"></div>
                  <span className="text-[12px] text-zinc-600 group-hover:text-zinc-900 transition-colors font-medium">
                    Cash
                  </span>
                </div>
                <span className="text-[12px] text-zinc-900 tabular-nums font-normal">
                  {cashPct.toFixed(0)}%
                </span>
              </div>
              <div className="flex items-center justify-between group cursor-default">
                <div className="flex items-center gap-2.5">
                  <div className="w-1.5 h-1.5 rounded-full bg-zinc-500"></div>
                  <span className="text-[12px] text-zinc-600 group-hover:text-zinc-900 transition-colors font-medium">
                    Invest
                  </span>
                </div>
                <span className="text-[12px] text-zinc-900 tabular-nums font-normal">
                  {investPct.toFixed(0)}%
                </span>
              </div>
              <div className="flex items-center justify-between group cursor-default">
                <div className="flex items-center gap-2.5">
                  <div className="w-1.5 h-1.5 rounded-full bg-zinc-300"></div>
                  <span className="text-[12px] text-zinc-600 group-hover:text-zinc-900 transition-colors font-medium">
                    Fixed
                  </span>
                </div>
                <span className="text-[12px] text-zinc-900 tabular-nums font-normal">
                  {fixedPct.toFixed(0)}%
                </span>
              </div>
            </div>
          </div>

          {/* Detailed breakdown by category */}
          {assetsBreakdown.length > 0 && (
            <div className="space-y-6 pt-6 border-t border-zinc-50">
              {/* Cash */}
              {assetsByCategory.cash && assetsByCategory.cash.length > 0 && (
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] text-zinc-500 font-medium">Liquid</span>
                  </div>
                  <div className="space-y-2 pl-2">
                    {assetsByCategory.cash.map((item, idx) => (
                      <div
                        key={idx}
                        className="flex items-center justify-between text-[11px] group"
                      >
                        <span className="text-zinc-500 truncate max-w-[140px] group-hover:text-zinc-700 transition-colors font-normal">
                          {item.name}
                        </span>
                        <span className="text-zinc-900 tabular-nums font-normal">
                          <span className="text-zinc-400">HK$</span>
                          {item.value.toLocaleString()}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Investments */}
              {assetsByCategory.invest && assetsByCategory.invest.length > 0 && (
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] text-zinc-500 font-medium">Portfolio</span>
                  </div>
                  <div className="space-y-2 pl-2">
                    {assetsByCategory.invest.map((item, idx) => (
                      <div
                        key={idx}
                        className="flex items-center justify-between text-[11px] group"
                      >
                        <span className="text-zinc-500 truncate max-w-[140px] group-hover:text-zinc-700 transition-colors font-normal">
                          {item.name}
                        </span>
                        <span className="text-zinc-900 tabular-nums font-normal">
                          <span className="text-zinc-400">HK$</span>
                          {item.value.toLocaleString()}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </section>

        {/* Legal & Security Note */}
        <section className="pt-10 border-t border-zinc-50">
          <div className="flex items-center gap-2 mb-2 opacity-60">
            <span className="text-[11px] font-medium text-zinc-400">Guardian V2.1</span>
          </div>
          <p className="text-[11px] leading-relaxed text-zinc-400 font-normal">
            All metrics sourced from Quant SSOT. Secure session active.
          </p>
        </section>
      </div>
    </div>
  )
}
