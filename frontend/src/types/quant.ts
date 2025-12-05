export interface CashFlowItem {
  period: string
  income: number
  expense: number
  net: number
}

export interface BurnRate {
  mean: number
  volatility: string
}

export interface SurvivalRunway {
  months: number
  status: 'Critical' | 'Warning' | 'Safe' | 'Healthy' | 'Infinite'
}

export interface ShockCase {
  income_drop_pct: number
  expense_increase_pct: number
  baseline_income: number
  baseline_expense: number
  baseline_net: number
  shock_income: number
  shock_expense: number
  shock_net: number
}

export interface ExpenseSpike {
  period: string
  expense: number
  zscore: number
}

export interface DuplicateTransaction {
  date: string
  description: string
  amount: number
}

export interface Anomalies {
  monthly_expense_spikes: ExpenseSpike[]
  duplicate_transactions: DuplicateTransaction[]
}

// New Types for Net Worth Snapshot
export interface AssetClass {
  name: string
  value: number
  allocation: number // 0-1
}

export interface NetWorth {
  total_assets: number
  total_liabilities: number
  net_worth: number
  assets_breakdown: AssetClass[]
}

// New Types for Monte Carlo
export interface MonteCarloResult {
  iterations: number
  confidence_interval_95: [number, number] // [low, high]
  median_outcome: number
  success_rate: number // 0-1 (e.g., probability of positive net worth in 10 years)
  simulated_paths: {
    year: number
    p10: number
    p50: number
    p90: number
  }[]
}

// New Types for Rebalancing
export interface RebalancingTarget {
  asset_class: string
  current_allocation: number // 0-1
  target_allocation: number // 0-1
  drift: number // difference
  action: 'Buy' | 'Sell' | 'Hold'
  amount: number // amount to buy/sell
}

export interface Rebalancing {
  targets: RebalancingTarget[]
  total_rebalance_amount: number
}

export interface QuantMetrics {
  burn_rate: BurnRate
  survival_runway: SurvivalRunway
  cash_flow: CashFlowItem[]
  shock_case: ShockCase
  top_expenses: [string, string][]
  income_summary: [string, string][]
  anomalies: Anomalies
  // New fields (optional for now until backend provides them)
  net_worth?: NetWorth
  monte_carlo?: MonteCarloResult
  rebalancing?: Rebalancing
}

export interface QuantMeta {
  transactions_analyzed: number
  date_range: {
    start: string
    end: string
  }
}

export interface QuantData {
  metrics: QuantMetrics
  meta: QuantMeta
}

export interface DeepScanResponse {
  quant: QuantData
}

export interface HealthResponse {
  status: string
  firefly_ok: boolean
}

export type LogType = 'info' | 'error' | 'success' | 'process' | 'warning'

export interface LogEntry {
  id: string
  message: string
  type: LogType
  timestamp: string
}
