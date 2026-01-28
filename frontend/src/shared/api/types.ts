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

// ============================================================================
// Re-export codegen types with cleaner names
// ============================================================================

// Quant Report (main response from /quant/deepscan)
export type QuantReport = components['schemas']['QuantReport']
export type QuantMetrics = components['schemas']['QuantMetrics']
export type QuantDeepScanRequest = components['schemas']['QuantDeepScanRequest']

// Financial Metrics
export type NetWorth = components['schemas']['NetWorth']
export type AssetBreakdownItem = components['schemas']['AssetBreakdownItem']
export type BurnRate = components['schemas']['BurnRate']
export type SurvivalRunway = components['schemas']['SurvivalRunway']
export type CashFlowItem = components['schemas']['CashFlowItem']
export type ShockCase = components['schemas']['ShockCase']

// Monte Carlo & Rebalancing
export type MonteCarloResult = components['schemas']['MonteCarloResult']
export type RebalancingResult = components['schemas']['RebalancingResult']
export type RebalancingTarget = components['schemas']['RebalancingTarget']

// Anomalies
export type AnomalyReport = components['schemas']['AnomalyReport']
export type Anomaly = components['schemas']['Anomaly']

// Historical Data
export type MonthlySnapshot = components['schemas']['MonthlySnapshot']

// Beancount
export type QueryRequest = components['schemas']['QueryRequest']
export type QueryResponse = components['schemas']['QueryResponse']

// Chat
export type ChatAnalysisRequest = components['schemas']['ChatAnalysisRequest']

// Chat v3 Contracts (will be available after running `npm run codegen`)
// These types are auto-generated from backend Pydantic models
export type TacticalActionProtocol = components['schemas']['TacticalActionProtocol']
export type StrategicSimulationMatrix = components['schemas']['StrategicSimulationMatrix']
export type DeepContextFramework = components['schemas']['DeepContextFramework']
export type GeneralAdviceResponse = components['schemas']['GeneralAdviceResponse']
export type ChatContractResponse =
  | TacticalActionProtocol
  | StrategicSimulationMatrix
  | DeepContextFramework
  | GeneralAdviceResponse

// Contract Sub-types
export type MonetaryAmount = components['schemas']['MonetaryAmount']
export type ComplianceAudit = components['schemas']['ComplianceAudit']
export type SummaryCard = components['schemas']['SummaryCard']
export type ExecutionStep = components['schemas']['ExecutionStep']
export type Scenario = components['schemas']['Scenario']
export type EligibilityItem = components['schemas']['EligibilityItem']

// ============================================================================
// Streaming Types (auto-generated from @agent_event decorated models)
// ============================================================================

/** Agent execution log entry for real-time UI updates (Anti-Dopamine UX) */
export type LogChunk = components['schemas']['LogChunk']

/** Progress update for long-running operations */
export type ProgressChunk = components['schemas']['ProgressChunk']

/** Final result chunk containing the response payload */
export type ResultChunk = components['schemas']['ResultChunk']

/** Error chunk for graceful error handling in streams */
export type ErrorChunk = components['schemas']['ErrorChunk']

/** Discriminated union of all streaming chunk types */
export type StreamChunk = components['schemas']['StreamChunk']

/** Union type for runtime discrimination */
export type StreamChunkUnion = LogChunk | ProgressChunk | ResultChunk | ErrorChunk

// Enums (defined locally if not in codegen schema)
export type UrgencyLevel = 'low' | 'medium' | 'high' | 'critical'
export type ResponseType = 'tactical_action' | 'simulation_matrix' | 'deep_context' | 'general_advice'
export type IntentType = 
  | 'RSU_VESTING' | 'TAX_LOSS_HARVEST' | 'REBALANCE' 
  | 'ISO_EXERCISE' | 'MEGA_BACKDOOR_ROTH' 
  | 'LIQUIDITY_CHECK' | 'EXPENSE_SIMULATION'
  | 'BUY_VS_RENT' | 'FIRE_PLANNING'
export type EligibilityStatus = 'MET' | 'NOT_MET' | 'UNKNOWN' | 'REQUIRES_VERIFICATION'

// Health (codegen returns loose type, we define stricter version)
export interface HealthResponse {
  status: string
  timestamp: string
  firefly_ok: boolean
  firefly_sample?: unknown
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
  liquid_assets_pre: number
  liquid_assets_post: number
  runway_pre_months: number | string
  runway_post_months: number | string
  expense_buffered_hkd: number
  /** Theoretical runway assuming income continues (9999 = infinite) */
  theoretical_runway?: number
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
