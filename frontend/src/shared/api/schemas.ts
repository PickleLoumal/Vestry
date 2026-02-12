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
  ledger_db_ok: z.boolean(),
})

export type HealthResponse = z.infer<typeof HealthResponseSchema>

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

