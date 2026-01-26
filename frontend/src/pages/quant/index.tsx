import './quant.css'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { OperationsBar, Console } from '../../components/layout'
import { 
  MetricCard, 
  StressTestChart, 
  CashFlowChart, 
  NetWorthCard,
  MonteCarloChart,
  InsightsPanel,
  BreakdownPanel
} from '../../components/dashboard'
import { useApi, useConsole } from '../../hooks'
import { formatCurrency, delay } from '../../lib/utils'
import type { 
  QuantReport, 
  MonteCarloResult, 
  NetWorth, 
  AnomalyReport, 
  RebalancingResult 
} from '@/shared/api/types'

export function QuantPage() {
  const { healthCheck, deepScan } = useApi() // Removed updateConfig/ConfigPanel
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
    log("Initiating system diagnostic handshake…", "process")
    try {
      const data = await healthCheck()
      log(`ACK RECEIVED. System Status: ${data.status.toUpperCase()}`, "success")
      const fireflyStatus = data.firefly_ok ? 'ESTABLISHED' : 'FAILED'
      log(`Ledger Link: ${fireflyStatus}`, data.firefly_ok ? "success" : "error")
      setIsConnected(true)
    } catch (e) {
      log(`HANDSHAKE FAILED: ${e instanceof Error ? e.message : 'Unknown error'}`, "error")
      setIsConnected(false)
    }
  }

  const handleDeepScan = async () => {
    setIsScanning(true)
    setDashboardReady(false)
    setShowConsole(true)
    log("DEEP SCAN SEQUENCE INITIATED", "info")

    try {
      log("Hydrating ledger from Firefly III…", "process")
      await delay(800)

      log("Constructing in-memory Beancount graph…", "process")
      await delay(800)

      log("Executing BQL analytics queries…", "process")
      await delay(600)

      log("Running Monte Carlo shock simulations…", "process")
      
      const data = await deepScan()
      
      log("Data stream received. Rendering dashboard…", "success")
      // /quant/deepscan returns QuantReport directly (not wrapped)
      setQuantData(data)
      setDashboardReady(true)
      setIsConnected(true)
      // Auto-hide console after success (optional, maybe keep it if user wants)
      // setShowConsole(false) 
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Unknown error'
      log(`CRITICAL FAILURE: ${msg}`, "error")
      
      if (msg.includes('All connection attempts failed')) {
        log("HINT: Check if Firefly III is running and accessible.", "warning")
      }
    } finally {
      setIsScanning(false)
      clearProcessing()
    }
  }

  const metrics = quantData?.metrics
  const meta = quantData?.meta as { transactions_analyzed?: number } | undefined

  const netWorth = metrics?.net_worth
  const monteCarlo = metrics?.monte_carlo
  const rebalancing = metrics?.rebalancing

  // Use actual monthly burn from runway calculation (net loss per month)
  // Fall back to burn_rate.mean (historical avg of deficit months) if not available
  const runwayMonthlyBurn = (metrics?.survival_runway as { monthly_burn?: number })?.monthly_burn
  let burnRate = runwayMonthlyBurn ?? metrics?.burn_rate.mean ?? 0
  let burnLabel = 'Monthly Burn Rate'
  // Compute volatility label from std if not provided
  const burnVolatility = (metrics?.burn_rate as { volatility?: string })?.volatility 
    ?? (metrics?.burn_rate.std && metrics.burn_rate.mean 
      ? (metrics.burn_rate.std / metrics.burn_rate.mean > 0.2 ? 'High' : 'Low') 
      : '--')
  if (burnRate === 0 && metrics?.cash_flow && metrics.cash_flow.length > 0) {
    const totalExp = metrics.cash_flow.reduce((sum, item) => sum + item.expense, 0)
    burnRate = totalExp / metrics.cash_flow.length
    burnLabel = 'Avg. Monthly Expense'
  }

  const runway = metrics?.survival_runway.months ?? 0
  const runwayStatus = metrics?.survival_runway.status ?? 'Critical'
  const runwayDisplay = runway === Infinity || runway > 999 ? '∞' : `${runway.toFixed(1)} Mo`
  const runwayIndicator = runwayStatus === 'Critical' ? 'critical' 
    : (runwayStatus === 'Safe' || runwayStatus === 'Healthy' || runwayStatus === 'Infinite') ? 'safe' 
    : 'warning'

  const lastMonth = metrics?.cash_flow && metrics.cash_flow.length > 0 
    ? metrics.cash_flow[metrics.cash_flow.length - 1] 
    : { net: 0 }
  const netCashFlow = lastMonth.net

  return (
    <div className="min-h-screen p-4 md:p-8 font-sans bg-noise text-brown-900 pb-32">
      {/* Header */}
      <header className="flex justify-between items-end mb-8 border-b border-brown-900/10 pb-6 max-w-[1800px] mx-auto">
        <div>
          <Link 
            to="/" 
            className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-brown-900/10 bg-white/30 text-[10px] font-mono uppercase tracking-widest text-brown-800 mb-4 hover:bg-white/50 transition-colors"
          >
            <span>←</span> Back to Home
          </Link>
          <h1 className="text-4xl font-sans font-medium tracking-tight text-brown-900">
            Vestry. <span className="text-brown-400 font-light text-2xl align-middle">Quant Engine</span>
          </h1>
        </div>
        <div className="text-right font-mono">
          <div className={`text-[10px] uppercase tracking-widest mb-1 flex items-center justify-end gap-2 ${
            isConnected ? 'text-green-700' : 'text-red-700/70'
          }`}>
            <span className={`w-2 h-2 rounded-full ${
              isConnected ? 'bg-green-600' : 'bg-red-500 animate-pulse'
            }`}></span>
            {isConnected ? 'Connected' : 'Disconnected'}
          </div>
          <div className="text-[10px] text-brown-900/40">
            SYS.VER.0.3.1 // TXS: {meta?.transactions_analyzed ?? '--'}
          </div>
        </div>
      </header>
      
      <main className="max-w-[1800px] mx-auto">
        
        {/* Operations Toolbar */}
        <OperationsBar
          shockIncome={shockIncome}
          shockExpense={shockExpense}
          onShockIncomeChange={setShockIncome}
          onShockExpenseChange={setShockExpense}
          onHealthCheck={handleHealthCheck}
          onDeepScan={handleDeepScan}
          isScanning={isScanning}
        />

        <div className={`space-y-6 transition-all duration-700 ${dashboardReady ? 'opacity-100 translate-y-0' : 'opacity-50 translate-y-4'}`}>
          
          {/* Row 1: Key Metrics */}
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-6">
            <MetricCard
              label="Net Worth"
              value={netWorth ? formatCurrency(netWorth.net_worth) : '--'}
              subtitle={netWorth ? `Assets: ${formatCurrency(netWorth.total_assets)}` : 'Loading...'}
              valueClassName="text-brown-900"
            />
            <MetricCard
              label="Survival Runway"
              value={metrics ? runwayDisplay : '--'}
              subtitle={`Status: ${runwayStatus}`}
              indicator={metrics ? runwayIndicator : 'none'}
              valueClassName={runwayStatus === 'Critical' ? 'text-red-700' : undefined}
            />
            <MetricCard
              label={burnLabel}
              value={metrics ? formatCurrency(burnRate) : '--'}
              subtitle={`Volatility: ${burnVolatility}`}
            />
            <MetricCard
              label="Net Cash Flow"
              value={metrics ? formatCurrency(netCashFlow) : '--'}
              subtitle="Last Month"
              valueClassName={netCashFlow >= 0 ? 'text-green-700' : 'text-red-700'}
            />
          </div>

          {/* Row 2: Wealth & Projections */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="lg:col-span-2">
              <MonteCarloChart data={monteCarlo as MonteCarloResult | undefined} />
            </div>
            <div className="lg:col-span-1">
              <NetWorthCard data={netWorth as NetWorth | undefined} />
            </div>
          </div>

          {/* Row 3: Flows & Stress */}
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
            <CashFlowChart cashFlow={metrics?.cash_flow ?? []} />
            <StressTestChart 
              shockCase={metrics?.shock_case ?? null} 
              baseBurn={burnRate}
            />
          </div>

          {/* Row 4: Details Lists */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className="h-96">
              <BreakdownPanel 
                income={metrics?.income_summary} 
                expense={metrics?.top_expenses} 
              />
            </div>
            <div className="h-96">
              <InsightsPanel 
                anomalies={metrics?.anomalies as AnomalyReport | undefined} 
                rebalancing={rebalancing as RebalancingResult | undefined} 
              />
            </div>
          </div>
        </div>
      </main>

      {/* Floating Console Drawer */}
      <div className={`fixed bottom-0 left-0 right-0 bg-paper-light border-t border-brown-900/10 shadow-[0_-4px_20px_rgba(0,0,0,0.05)] transition-transform duration-300 z-50 ${showConsole ? 'translate-y-0' : 'translate-y-full'}`}>
        <div className="max-w-[1800px] mx-auto">
          <div 
            className="flex justify-between items-center p-2 cursor-pointer hover:bg-brown-900/5"
            onClick={() => setShowConsole(false)}
          >
            <span className="text-[10px] font-mono uppercase tracking-widest text-brown-900/40 px-2">System Console</span>
            <span className="text-[10px] text-brown-900/40 px-2">▼ Close</span>
          </div>
          <div className="h-48 overflow-hidden">
             <Console logs={logs} />
          </div>
        </div>
      </div>
      
      {/* Console Toggle (if hidden) */}
      {!showConsole && (
        <div 
          className="fixed bottom-4 right-4 z-50 bg-brown-900 text-paper-light px-4 py-2 rounded-full shadow-lg cursor-pointer text-xs font-mono uppercase tracking-widest hover:bg-brown-800 transition-all"
          onClick={() => setShowConsole(true)}
        >
          &gt;_ Console
        </div>
      )}

    </div>
  )
}

export default QuantPage
