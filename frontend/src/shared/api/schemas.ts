/**
 * Zod Schemas for API Runtime Validation
 *
 * These schemas provide runtime type safety for API responses.
 * Types are inferred from schemas using z.infer<typeof Schema>.
 */

import { z } from 'zod'

// ============================================================================
// Health
// ============================================================================

export const HealthResponseSchema = z.object({
  status: z.string(),
  timestamp: z.string(),
  firefly_ok: z.boolean(),
  firefly_sample: z.unknown().optional(),
})

export type HealthResponse = z.infer<typeof HealthResponseSchema>

// ============================================================================
// Beancount
// ============================================================================

export const BeancountEntriesResponseSchema = z.object({
  generated_at: z.string(),
  transactions: z.number(),
  source: z.object({
    limit: z.number(),
    max_pages: z.number(),
  }),
  beancount: z.string(),
})

export type BeancountEntriesResponse = z.infer<typeof BeancountEntriesResponseSchema>

export const BeancountQueryResponseSchema = z.object({
  headers: z.array(z.string()),
  rows: z.array(z.array(z.string())),
  generated_at: z.string(),
  source: z.object({
    limit: z.number(),
    max_pages: z.number(),
  }),
})

export type BeancountQueryResponse = z.infer<typeof BeancountQueryResponseSchema>

// ============================================================================
// Deep Scan
// ============================================================================

export const DeepScanResponseSchema = z.object({
  scout: z.unknown().optional(),
  quant: z.unknown().optional(),
  guardian: z.unknown().optional(),
  strategist: z.unknown().optional(),
})

export type DeepScanResponse = z.infer<typeof DeepScanResponseSchema>

// ============================================================================
// Chat Analysis
// ============================================================================

export const ChatAnalyzeParamsSchema = z.object({
  query: z.string().min(1).max(2000),
  proposed_expense: z.number().positive(),
  expense_currency: z.string().length(3).regex(/^[A-Z]{3}$/).default('HKD'),
  portfolio_context: z.array(z.string()).max(20).default(['HKD', 'USD', 'JPY']),
})

export type ChatAnalyzeParams = z.infer<typeof ChatAnalyzeParamsSchema>

export const ChatAnalyzeResponseSchema = z.object({
  query: z.string(),
  proposed_expense: z.object({
    amount: z.number(),
    currency: z.string(),
    hkd_equivalent: z.number(),
  }),
  current_position: z.object({
    liquid_assets: z.number(),
    avg_monthly_income: z.number(),
    avg_monthly_expense: z.number(),
    avg_net_flow: z.number(),
    current_runway_months: z.number(),
  }),
  post_trip_projection: z.object({
    simulated_expense: z.number(),
    simulated_net_flow: z.number(),
    new_runway_months: z.number(),
    cash_after_trip: z.number(),
  }),
  assessment: z.string(),
  tactical_options: z.array(z.string()),
  scout_intel: z.unknown(),
})

export type ChatAnalyzeResponse = z.infer<typeof ChatAnalyzeResponseSchema>

// ============================================================================
// Quant Metrics (for future use)
// ============================================================================

export const BurnRateSchema = z.object({
  mean: z.number(),
  volatility: z.enum(['low', 'medium', 'high']),
})

export const SurvivalRunwaySchema = z.object({
  months: z.number(),
  status: z.enum(['healthy', 'caution', 'critical']),
})

export const CashFlowItemSchema = z.object({
  period: z.string(),
  income: z.number(),
  expense: z.number(),
  net: z.number(),
})

export const AssetClassSchema = z.object({
  name: z.string(),
  value: z.number(),
  allocation: z.number().min(0).max(1),
})

export const NetWorthSchema = z.object({
  total_assets: z.number(),
  total_liabilities: z.number(),
  net_worth: z.number(),
  assets_breakdown: z.array(AssetClassSchema),
})

// ============================================================================
// Validation Helpers
// ============================================================================

/**
 * Safely parse API response with Zod schema.
 * Returns parsed data or throws with detailed error.
 */
export function parseApiResponse<T>(schema: z.ZodSchema<T>, data: unknown): T {
  const result = schema.safeParse(data)
  if (!result.success) {
    const errors = result.error.errors.map((e) => `${e.path.join('.')}: ${e.message}`).join(', ')
    throw new Error(`API response validation failed: ${errors}`)
  }
  return result.data
}

/**
 * Safely parse or return null on failure.
 */
export function safeParseApiResponse<T>(schema: z.ZodSchema<T>, data: unknown): T | null {
  const result = schema.safeParse(data)
  return result.success ? result.data : null
}

