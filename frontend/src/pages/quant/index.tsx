import './quant.css'
import type {
  AnomalyReport,
  MonteCarloResult,
  MonthlySnapshot,
  NetWorth,
  QuantReport,
  RebalancingResult,
} from '@/shared/api/types'
import { useState } from 'react'
import {
  BreakdownPanel,
  CashFlowChart,
  InsightsPanel,
  MonteCarloChart,
  NetWorthCard,
  NetWorthTrendChart,
  StressTestChart,
} from '../../components/dashboard'
import { Console } from '../../components/layout'
import { useApi, useConsole } from '../../hooks'
import { delay, formatCurrency } from '../../lib/utils'
import { cn } from '../../lib/utils'

export function QuantPage() {
  const { healthCheck, deepScan } = useApi()
  const { logs, log, clearProcessing } = useConsole()

  const [isConnected, setIsConnected] = useState(false)
  const [isScanning, setIsScanning] = useState(false)
  const [dashboardReady, setDashboardReady] = useState(false)
  const [quantData, setQuantData] = useState<QuantReport | null>(null)

  const [shockIncome, setShockIncome] = useState(20)
  const [shockExpense, setShockExpense] = useState(10)
  const [showConsole, setShowConsole] = useState(false)

  const handleHealthCheck = async () => {
    setShowConsole(true)
    log('Initiating system diagnostic handshake…', 'process')
    try {
      const data = await healthCheck()
      log(`ACK RECEIVED. System Status: ${data.status.toUpperCase()}`, 'success')
      const ledgerStatus = data.ledger_db_ok ? 'ESTABLISHED' : 'FAILED'
      log(`Ledger Link: ${ledgerStatus}`, data.ledger_db_ok ? 'success' : 'error')
      setIsConnected(true)
    } catch (e) {
      log(`HANDSHAKE FAILED: ${e instanceof Error ? e.message : 'Unknown error'}`, 'error')
      setIsConnected(false)
    }
  }

  const handleDeepScan = async () => {
    setIsScanning(true)
    setDashboardReady(false)
    setShowConsole(true)
    log('DEEP SCAN SEQUENCE INITIATED', 'info')

    try {
      log('Hydrating ledger from PostgreSQL…', 'process')
      await delay(800)

      log('Constructing in-memory ledger model…', 'process')
      await delay(800)

      log('Running analytics…', 'process')
      await delay(600)

      log('Running Monte Carlo shock simulations…', 'process')

      const data = await deepScan()

      log('Data stream received. Rendering dashboard…', 'success')
      setQuantData(data)
      setDashboardReady(true)
      setIsConnected(true)
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Unknown error'
      log(`CRITICAL FAILURE: ${msg}`, 'error')

      if (msg.includes('All connection attempts failed')) {
        log('HINT: Check if PostgreSQL ledger service is running and accessible.', 'warning')
      }
    } finally {
      setIsScanning(false)
      clearProcessing()
    }
  }

  const metrics = quantData?.metrics
  const netWorth = metrics?.net_worth
  const monteCarlo = metrics?.monte_carlo
  const rebalancing = metrics?.rebalancing

  const runwayMonthlyBurn = (metrics?.survival_runway as { monthly_burn?: number })?.monthly_burn
  let burnRate = runwayMonthlyBurn ?? metrics?.burn_rate.mean ?? 0
  let burnLabel = 'Monthly Burn Rate'
  const burnVolatility =
    (metrics?.burn_rate as { volatility?: string })?.volatility ??
    (metrics?.burn_rate.std && metrics.burn_rate.mean
      ? metrics.burn_rate.std / metrics.burn_rate.mean > 0.2
        ? 'High'
        : 'Low'
      : '--')
  if (burnRate === 0 && metrics?.cash_flow && metrics.cash_flow.length > 0) {
    const totalExp = metrics.cash_flow.reduce((sum, item) => sum + item.expense, 0)
    burnRate = totalExp / metrics.cash_flow.length
    burnLabel = 'Avg. Monthly Expense'
  }

  const runway = metrics?.survival_runway.months ?? 0
  const runwayStatus = metrics?.survival_runway.status ?? 'Critical'
  const runwayDisplay =
    runway === Number.POSITIVE_INFINITY || runway > 999 ? '∞' : `${runway.toFixed(1)} Mo`

  const lastMonth =
    metrics?.cash_flow && metrics.cash_flow.length > 0
      ? metrics.cash_flow[metrics.cash_flow.length - 1]
      : { net: 0 }
  const netCashFlow = lastMonth.net

  // Calculate starting balance: net_worth - sum(cash_flow.net)
  // This ensures Cash Flow chart Total equals current net worth
  const cashFlowStartingBalance = (() => {
    if (!netWorth?.net_worth || !metrics?.cash_flow) return 0
    const totalCashFlow = metrics.cash_flow.reduce((sum, item) => sum + item.net, 0)
    return netWorth.net_worth - totalCashFlow
  })()

  return (
    <div className="min-h-screen bg-white text-zinc-900 font-sans pt-[64px] relative selection:bg-zinc-900 selection:text-white">
      {/* Background Noise Texture */}
      <div className="absolute inset-0 bg-noise opacity-30 pointer-events-none mix-blend-multiply fixed" />

      <main className="w-full px-8 lg:px-16 py-12 relative z-10">
        {/* Header Section - Full Width, Bold Typography, No Italics */}
        <div className="flex flex-col md:flex-row justify-between items-start md:items-center mb-32 gap-8 border-b border-zinc-900 pb-8">
          <div>
            <h1 className="text-[10px] font-mono uppercase tracking-[0.3em] text-zinc-400 mb-2">
              Financial Intelligence
            </h1>
            <div className="text-6xl font-light tracking-tighter text-zinc-900">
              Quantitative Analysis
            </div>
          </div>

          <div className="flex items-center gap-12">
            {/* Simulation Controls - Minimalist */}
            <div className="flex gap-12 border-r border-zinc-200 pr-12">
              <div className="group">
                <label className="block text-[9px] font-mono uppercase tracking-widest text-zinc-400 mb-2 group-hover:text-zinc-600 transition-colors">
                  Income Shock
                </label>
                <div className="flex items-baseline gap-1">
                  <input
                    type="number"
                    value={shockIncome}
                    onChange={(e) => setShockIncome(Number(e.target.value))}
                    className="bg-transparent border-b border-zinc-200 w-16 text-2xl font-light text-zinc-900 focus:outline-none focus:border-zinc-900 transition-colors"
                  />
                  <span className="text-sm font-mono text-zinc-400">%</span>
                </div>
              </div>
              <div className="group">
                <label className="block text-[9px] font-mono uppercase tracking-widest text-zinc-400 mb-2 group-hover:text-zinc-600 transition-colors">
                  Expense Shock
                </label>
                <div className="flex items-baseline gap-1">
                  <input
                    type="number"
                    value={shockExpense}
                    onChange={(e) => setShockExpense(Number(e.target.value))}
                    className="bg-transparent border-b border-zinc-200 w-16 text-2xl font-light text-zinc-900 focus:outline-none focus:border-zinc-900 transition-colors"
                  />
                  <span className="text-sm font-mono text-zinc-400">%</span>
                </div>
              </div>
            </div>

            {/* Actions */}
            <div className="flex gap-8 items-center">
              <button
                onClick={handleHealthCheck}
                className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 hover:text-zinc-900 transition-colors py-2"
              >
                Diagnostics
              </button>
              <button
                onClick={handleDeepScan}
                disabled={isScanning}
                className="text-[10px] font-mono uppercase tracking-[0.2em] bg-zinc-900 text-white px-8 py-3 hover:bg-zinc-800 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isScanning ? 'Scanning...' : 'Deep Scan'}
              </button>
            </div>
          </div>
        </div>

        <div
          className={`space-y-48 transition-all duration-1000 ${dashboardReady ? 'opacity-100 translate-y-0' : 'opacity-30 translate-y-8'}`}
        >
          {/* Key Metrics - Massive Typography, Full Width Layout */}
          <div className="grid grid-cols-1 lg:grid-cols-4 gap-16 lg:gap-0 divide-y lg:divide-y-0 lg:divide-x divide-zinc-100">
            <div className="space-y-4 lg:pr-16">
              <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400">
                Net Worth
              </div>
              <div
                className={cn(
                  'text-5xl lg:text-7xl font-light text-zinc-900 tracking-tighter',
                  !netWorth && 'animate-pulse bg-zinc-100 text-transparent rounded w-32'
                )}
              >
                {netWorth ? formatCurrency(netWorth.net_worth) : '---'}
              </div>
              <div className="text-sm font-mono text-zinc-400 pt-2 border-t border-zinc-50 inline-block mt-2">
                Assets: {netWorth ? formatCurrency(netWorth.total_assets) : '---'}
              </div>
            </div>

            <div className="space-y-4 lg:px-16">
              <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400">
                Runway
              </div>
              <div
                className={cn(
                  'text-5xl lg:text-7xl font-light tracking-tighter',
                  !metrics && 'animate-pulse bg-zinc-100 text-transparent rounded w-24',
                  runwayStatus === 'Critical' ? 'text-rose-600' : 'text-zinc-900'
                )}
              >
                {metrics ? runwayDisplay : '---'}
              </div>
              <div className="text-sm font-mono text-zinc-400 pt-2 border-t border-zinc-50 inline-block mt-2 flex items-center gap-2">
                Status:{' '}
                <span
                  className={cn(
                    'uppercase',
                    runwayStatus === 'Critical' ? 'text-rose-600' : 'text-emerald-600'
                  )}
                >
                  {runwayStatus}
                </span>
              </div>
            </div>

            <div className="space-y-4 lg:px-16">
              <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400">
                {burnLabel}
              </div>
              <div
                className={cn(
                  'text-5xl lg:text-7xl font-light text-zinc-900 tracking-tighter',
                  !metrics && 'animate-pulse bg-zinc-100 text-transparent rounded w-32'
                )}
              >
                {metrics ? formatCurrency(burnRate) : '---'}
              </div>
              <div className="text-sm font-mono text-zinc-400 pt-2 border-t border-zinc-50 inline-block mt-2">
                Volatility: {burnVolatility}
              </div>
            </div>

            <div className="space-y-4 lg:pl-16">
              <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400">
                Net Cash Flow
              </div>
              <div
                className={cn(
                  'text-5xl lg:text-7xl font-light tracking-tighter',
                  !metrics && 'animate-pulse bg-zinc-100 text-transparent rounded w-32',
                  netCashFlow >= 0 ? 'text-emerald-600' : 'text-rose-600'
                )}
              >
                {metrics ? formatCurrency(netCashFlow) : '---'}
              </div>
              <div className="text-sm font-mono text-zinc-400 pt-2 border-t border-zinc-50 inline-block mt-2">
                Last Month
              </div>
            </div>
          </div>

          {/* Primary Analysis Section - Full Width Split */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-24">
            {/* Monte Carlo - Dominant Visual */}
            <div className="lg:col-span-2 space-y-12">
              <div className="flex justify-between items-end border-b border-zinc-900 pb-6">
                <h3 className="text-3xl font-light tracking-tight text-zinc-900">
                  Monte Carlo Projection
                </h3>
                <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-400">
                  10-Year Probability Cloud
                </div>
              </div>
              <div className="h-[500px] w-full grayscale-[0.8] hover:grayscale-0 transition-all duration-700">
                <MonteCarloChart data={monteCarlo as MonteCarloResult | undefined} />
              </div>
            </div>

            {/* Net Worth Breakdown - Supporting Visual */}
            <div className="lg:col-span-1 space-y-12">
              <div className="flex justify-between items-end border-b border-zinc-900 pb-6">
                <h3 className="text-3xl font-light tracking-tight text-zinc-900">
                  Asset Allocation
                </h3>
                <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-400">
                  Current Distribution
                </div>
              </div>
              <div className="h-[500px]">
                <NetWorthCard data={netWorth as NetWorth | undefined} />
              </div>
            </div>
          </div>

          {/* Trend Analysis - Full Width Strip */}
          <div className="space-y-12">
            <div className="flex justify-between items-end border-b border-zinc-900 pb-6">
              <h3 className="text-3xl font-light tracking-tight text-zinc-900">
                Wealth Trajectory
              </h3>
              <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-400">
                Historical Net Worth
              </div>
            </div>
            <div className="h-[450px] w-full">
              <NetWorthTrendChart
                data={metrics?.monthly_snapshots as MonthlySnapshot[] | null | undefined}
                showPeriodSelector={true}
              />
            </div>
          </div>

          {/* Secondary Analysis Grid - 50/50 Split */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-24">
            <div className="space-y-12">
              <div className="flex justify-between items-end border-b border-zinc-900 pb-6">
                <h3 className="text-3xl font-light tracking-tight text-zinc-900">
                  Cash Flow Waterfall
                </h3>
                <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-400">
                  Income vs Expense
                </div>
              </div>
              <div className="h-[400px]">
                <CashFlowChart
                  cashFlow={metrics?.cash_flow ?? []}
                  startingBalance={cashFlowStartingBalance}
                />
              </div>
            </div>

            <div className="space-y-12">
              <div className="flex justify-between items-end border-b border-zinc-900 pb-6">
                <h3 className="text-3xl font-light tracking-tight text-zinc-900">Stress Testing</h3>
                <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-400">
                  Shock Scenario Impact
                </div>
              </div>
              <div className="h-[400px]">
                <StressTestChart shockCase={metrics?.shock_case ?? null} baseBurn={burnRate} />
              </div>
            </div>
          </div>

          {/* Detailed Breakdown - Full Width Split */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-24 pb-32">
            <div className="space-y-12">
              <div className="flex justify-between items-end border-b border-zinc-900 pb-6">
                <h3 className="text-3xl font-light tracking-tight text-zinc-900">Flow Breakdown</h3>
              </div>
              <div className="h-[500px]">
                <BreakdownPanel income={metrics?.income_summary} expense={metrics?.top_expenses} />
              </div>
            </div>

            <div className="space-y-12">
              <div className="flex justify-between items-end border-b border-zinc-900 pb-6">
                <h3 className="text-3xl font-light tracking-tight text-zinc-900">
                  Strategic Insights
                </h3>
              </div>
              <div className="h-[500px]">
                <InsightsPanel
                  anomalies={metrics?.anomalies as AnomalyReport | undefined}
                  rebalancing={rebalancing as RebalancingResult | undefined}
                />
              </div>
            </div>
          </div>
        </div>
      </main>

      {/* Floating Console Drawer - Minimalist */}
      <div
        className={`fixed bottom-0 left-0 right-0 bg-white/90 backdrop-blur-xl border-t border-zinc-200 transition-transform duration-500 z-50 ${showConsole ? 'translate-y-0' : 'translate-y-full'}`}
      >
        <div className="w-full px-8 lg:px-16">
          <div
            className="flex justify-between items-center p-4 cursor-pointer hover:bg-zinc-50"
            onClick={() => setShowConsole(false)}
          >
            <span className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400">
              System Console
            </span>
            <span className="text-[10px] font-mono text-zinc-400">Close</span>
          </div>
          <div className="h-48 overflow-hidden px-4 pb-4">
            <Console logs={logs} />
          </div>
        </div>
      </div>

      {/* Console Toggle */}
      {!showConsole && (
        <div className="fixed bottom-8 right-8 z-50" onClick={() => setShowConsole(true)}>
          <div className="bg-zinc-900 text-white w-10 h-10 flex items-center justify-center rounded-full shadow-2xl cursor-pointer hover:scale-110 transition-transform">
            <span className="font-mono text-xs">&gt;_</span>
          </div>
        </div>
      )}
    </div>
  )
}

export default QuantPage
