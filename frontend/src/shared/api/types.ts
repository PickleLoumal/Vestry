/**
 * API Types
 *
 * Centralized type exports from OpenAPI codegen.
 * All API-related types should be imported from this file.
 *
 * Usage:
 *   import { QuantReport, NetWorth, CashFlowItem } from '@/shared/api/types'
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

// Beancount
export type QueryRequest = components['schemas']['QueryRequest']
export type QueryResponse = components['schemas']['QueryResponse']

// Chat
export type ChatAnalysisRequest = components['schemas']['ChatAnalysisRequest']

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

// ============================================================================
// Legacy type aliases (for gradual migration)
// These map old names to new codegen names
// ============================================================================

/** @deprecated Use RebalancingResult instead */
export type Rebalancing = RebalancingResult

/** @deprecated Use AnomalyReport instead */
export type Anomalies = AnomalyReport
