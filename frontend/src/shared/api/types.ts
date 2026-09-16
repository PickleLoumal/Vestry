/**
 * API Types (Legacy)
 *
 * ⚠️  MIGRATION NOTICE:
 * This file is being phased out in favor of Orval-generated types.
 *
 * For NEW code, import from:
 *   import type { QuantReport, LogChunk } from '@/shared/api/generated/model'
 *
 * Or via barrel export:
 *   import type { QuantReport, LogChunk } from '@/shared/api'
 *
 * This file remains for backward compatibility with existing code.
 * The types here are aliases to openapi-typescript generated schema.ts.
 *
 * To regenerate types after backend changes:
 *   cd frontend && npm run codegen
 */

import type { components } from './schema'
import type { RunwayState } from './generated/model/runwayState'

// ============================================================================
// Re-export codegen types with cleaner names
// ============================================================================

// Quant Report (main response from /quant/deepscan)
export type QuantReport = components['schemas']['QuantReport']
export type QuantMetrics = components['schemas']['QuantMetrics']
export type QuantDeepScanRequest = components['schemas']['QuantDeepScanRequest']
export type AccountActivitySeries = components['schemas']['AccountActivitySeries']
export type AccountActivityDayPoint = components['schemas']['AccountActivityDayPoint']

// Financial Metrics
export type NetWorth = components['schemas']['NetWorth']
export type AssetBreakdownItem = components['schemas']['AssetBreakdownItem']
export type BurnRate = components['schemas']['BurnRate']
export type SurvivalRunway = components['schemas']['SurvivalRunway']
export type CashFlowItem = components['schemas']['CashFlowItem']
export type CategorySummary = components['schemas']['CategorySummary']
export type ShockCase = components['schemas']['ShockCase']

// Monte Carlo & Rebalancing
export type MonteCarloResult = components['schemas']['MonteCarloResult']
export type RebalancingResult = components['schemas']['RebalancingResult']
export type RebalancingTarget = components['schemas']['RebalancingTarget']

// Anomalies
export type AnomalyReport = components['schemas']['AnomalyReport']
export type ExpenseSpike = components['schemas']['ExpenseSpike']
export type DuplicateReviewGroup = components['schemas']['DuplicateReviewGroup']

// Historical Data
export type MonthlySnapshot = components['schemas']['MonthlySnapshot']

// Chat v3 Contracts
// These are legacy frontend-only render contracts. The current backend OpenAPI
// schema no longer exposes them as named components, but stale contract widgets
// still consume the shapes directly.
export interface ChatAnalysisRequest {
  query: string
  context?: Record<string, unknown> | null
}

export interface MonetaryAmount {
  amount?: number | string | null
  currency?: string | null
  confidence_interval?: string | null
}

export interface SummaryCard {
  headline: string
  primary_rationale: string
  urgency_level: UrgencyLevel
}

export interface ExecutionStep {
  step_number: number
  action: string
  details?: string | null
  estimated_value?: MonetaryAmount | null
}

export interface ComplianceAudit {
  blocked?: boolean
  block_reason?: string | null
  warnings?: string[]
  guardian_verified?: boolean
}

export interface TacticalActionProtocol {
  response_type?: 'tactical_action'
  decision_id: string
  intent?: IntentType | string
  summary_card: SummaryCard
  quantitative_impact: {
    cash_inflow_estimate?: MonetaryAmount | null
    tax_liability_reserved?: MonetaryAmount | null
    [key: string]: unknown
  }
  execution_plan: ExecutionStep[]
  compliance_audit?: ComplianceAudit
  data_sources?: unknown
}

export interface Scenario {
  scenario_id: string
  scenario_name: string
  description?: string
  outcome: {
    net_worth_outcome?: MonetaryAmount | null
    liquidity_score?: number
    risk_level?: 'low' | 'medium' | 'high' | string
    key_assumptions?: string[]
    [key: string]: unknown
  }
}

export interface StrategicSimulationMatrix {
  response_type?: 'simulation_matrix'
  simulation_id?: string
  simulation_title: string
  simulation_horizon?: string | null
  scenarios: Scenario[]
  decision_metrics: {
    recommended_scenario?: string | null
    crossover_point?: string | null
    break_even_horizon?: string | null
    confidence_level?: number
    [key: string]: unknown
  }
  sensitivity_analysis?: Array<{
    variable?: string
    impact_statement?: string
    [key: string]: unknown
  }>
  monte_carlo_iterations?: number | null
}

export interface EligibilityItem {
  requirement: string
  status: EligibilityStatus
  notes?: string | null
}

export interface DeepContextFramework {
  response_type?: 'deep_context'
  concept_id: string
  concept_name: string
  eli5_explanation: string
  detailed_explanation?: string | null
  eligibility_checklist?: EligibilityItem[]
  guardian_warning?: string | null
  related_concepts?: string[]
  external_references?: string[]
}

export interface GeneralAdviceResponse {
  response_type?: 'general_advice'
  status?: string
  advice?: string
  assessment?: Record<string, unknown>
  tactical_options?: string[]
  [key: string]: unknown
}
export type ChatContractResponse =
  | TacticalActionProtocol
  | StrategicSimulationMatrix
  | DeepContextFramework
  | GeneralAdviceResponse

// ============================================================================
// Legacy note
// ============================================================================
//
// Streaming runtime types now live in `shared/api/streaming.ts`.
// This file keeps only REST/OpenAPI-derived types.

// Enums (defined locally if not in codegen schema)
export type UrgencyLevel = 'low' | 'medium' | 'high' | 'critical'
export type ResponseType =
  | 'tactical_action'
  | 'simulation_matrix'
  | 'deep_context'
  | 'general_advice'
export type IntentType =
  | 'RSU_VESTING'
  | 'TAX_LOSS_HARVEST'
  | 'REBALANCE'
  | 'ISO_EXERCISE'
  | 'MEGA_BACKDOOR_ROTH'
  | 'LIQUIDITY_CHECK'
  | 'EXPENSE_SIMULATION'
  | 'BUY_VS_RENT'
  | 'FIRE_PLANNING'
export type EligibilityStatus = 'MET' | 'NOT_MET' | 'UNKNOWN' | 'REQUIRES_VERIFICATION'

// Health (codegen returns loose type, we define stricter version)
export interface HealthResponse {
  status: string
  timestamp: string
  ledger_db_ok: boolean
}

// ============================================================================
// Frontend-only types (not in backend API)
// ============================================================================

/**
 * Console log entry for UI display
 */
export type LogType = 'info' | 'error' | 'success' | 'process' | 'warning'

export interface LogEntry {
  id: string
  message: string
  type: LogType
  timestamp: string
}

/**
 * Execution log entry from agent pipeline
 */
export interface ExecutionLogEntry {
  agent: string
  action: string
  timestamp?: number
}

/**
 * Scout signal from intelligence gathering
 */
export interface ScoutSignal {
  type: 'info' | 'warning' | 'alert' | 'opportunity' | 'risk'
  level: 'low' | 'medium' | 'high'
  description: string
  citation?: string | null
}

/**
 * Scout intelligence data
 */
export interface ScoutData {
  summary: string
  signals: ScoutSignal[]
  market_data: Record<string, number | string | null>
}

/**
 * Quant simulation result
 */
export interface QuantSimulation {
  liquid_assets_pre: number | null
  liquid_assets_post: number | null
  expense_reporting_amount: number
  expense_buffered_reporting_amount: number
  emergency_coverage_pre_months: number | null
  emergency_coverage_post_months: number | null
  emergency_coverage_pre_state: RunwayState
  emergency_coverage_post_state: RunwayState
  net_burn_runway_pre_months: number | null
  net_burn_runway_post_months: number | null
  net_burn_runway_pre_state: RunwayState
  net_burn_runway_post_state: RunwayState
  recovery_months_to_restore_spend?: number | null
}

/**
 * Net worth breakdown from QuantMetrics
 */
export interface NetWorthData {
  total_assets: number
  assets_breakdown?: Array<{ category: string; amount: number }>
}

/**
 * Survival runway from QuantMetrics
 */
export interface SurvivalRunwayData {
  months: number
  status: string
}

/**
 * Burn rate from QuantMetrics
 */
export interface BurnRateData {
  mean: number
  median?: number
  std_dev?: number
}

/**
 * Quant metrics summary (full structure from QuantMetrics)
 */
export interface QuantMetricsSummary {
  // Legacy fields
  avg_monthly_income?: number
  avg_monthly_expense?: number
  avg_monthly_net_flow?: number

  // New QuantMetrics fields
  net_worth?: NetWorthData
  survival_runway?: SurvivalRunwayData
  burn_rate?: BurnRateData
}

/**
 * Quant data from analysis
 */
export interface QuantData {
  simulation?: QuantSimulation
  metrics?: QuantMetricsSummary
}

/**
 * Chat analysis result
 */
export interface ChatResult {
  status: 'ok' | 'warning' | 'critical'
  advice: string
  assessment: {
    cash_flow_status: string | null
    runway_status: string | null
    recommendation: string
  }
  tactical_options: string[]
}

/**
 * Scout intelligence payload (legacy format)
 */
export interface ScoutIntel {
  summary: string
  signals: ScoutSignal[]
  sources?: string[]
  market_data?: Record<string, number | string | null>
}

/**
 * Expense/income position item (flexible for legacy formats)
 */
export interface PositionItem {
  amount?: number
  currency?: string
  description?: string
  // Legacy fields
  liquid_assets?: number
  current_runway_months?: number | string
  avg_net_flow?: number
}

/**
 * Post-trip or future projection
 */
export interface Projection {
  liquid_assets?: number
  runway_months?: number | string
  new_runway_months?: number | string
  simulated_expense?: number
  notes?: string
}

/**
 * Assessment result (legacy format)
 */
export interface Assessment {
  cash_flow_status?: string | null
  runway_status?: string | null
  recommendation?: string
  risk_level?: 'low' | 'medium' | 'high'
}

/**
 * Chat response from /agents/chat/* endpoints
 *
 * NOTE: This is a frontend-defined type for streaming responses.
 * The backend uses NDJSON streaming, so there's no OpenAPI schema for this.
 * Includes legacy fields for backward compatibility with older API versions.
 */
export interface ChatResponse {
  query: string
  plan?: {
    intent_summary: string
    reasoning: string
  }
  is_quick_reply?: boolean
  query_type?: string
  result?: ChatResult
  scout_data?: ScoutData
  quant_data?: QuantData
  execution_logs?: ExecutionLogEntry[]

  // Legacy fields (for backward compatibility)
  proposed_expense?: PositionItem
  current_position?: PositionItem
  post_trip_projection?: Projection
  assessment?: Assessment
  tactical_options?: string[]
  scout_intel?: ScoutIntel
}

// ============================================================================
// Legacy type aliases (for gradual migration)
// These map old names to new codegen names
// ============================================================================

/** @deprecated Use RebalancingResult instead */
export type Rebalancing = RebalancingResult

/** @deprecated Use AnomalyReport instead */
export type Anomalies = AnomalyReport
