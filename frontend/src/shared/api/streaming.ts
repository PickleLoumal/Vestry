/**
 * Streaming API Handler with Zod Runtime Validation
 *
 * This module handles both Responses-native SSE and legacy NDJSON streams
 * from the backend agent pipeline, providing type-safe parsing and
 * real-time validation.
 *
 * Architecture:
 *   Backend (FastAPI) → SSE / NDJSON → StreamParser → Zod Validation → UI
 *
 * @see vestry/presentation/schemas/streaming.py (backend definitions)
 * @see .cursor/rules/project-rules/schema-registry.mdc (type sync guide)
 */

import { z } from 'zod'

import { getApiBaseUrl, getAuthToken } from './runtime'
import type {
  AnalysisSseEvent,
  SseApprovalPayload,
  SseDonePayload,
  SseErrorChunk,
  SseFactPayload,
  SseRefPayload,
  SseSourcePayload,
  SseTextPayload,
  SseThinkingPayload,
  SseToolEndPayload,
  SseToolStartPayload,
} from './sse'

// =============================================================================
// Zod Schemas (Single Source of Truth for Runtime Validation)
// =============================================================================

export const FactSourceSchema = z.enum(['quant', 'calc', 'scout'])
export const FactKindSchema = z.enum([
  'metric',
  'price',
  'ratio',
  'cashflow',
  'simulation',
  'derived',
])
export const FactScopeSchema = z.enum(['user_financial', 'external_market', 'derived'])

export const FactRowSchema = z.object({
  id: z.string().min(1),
  source: FactSourceSchema,
  kind: FactKindSchema,
  label: z.string().min(1),
  numeric_value: z.number().nullable().optional(),
  display_value: z.string().min(1),
  unit: z.string().nullable().optional(),
  currency: z.string().nullable().optional(),
  query_timestamp: z.string().min(1),
  tool_name: z.string().nullable().optional(),
  api_endpoint: z.string().nullable().optional(),
  field_path: z.string().nullable().optional(),
  raw_fields: z.array(z.string()).nullable().optional(),
  url: z.string().nullable().optional(),
  calculation_method: z.string().nullable().optional(),
  confidence: z.number().nullable().optional(),
  fact_scope: FactScopeSchema,
  group: z.string().nullable().optional(),
  display_order: z.number().nullable().optional(),
})

export const AnalysisTextPartSchema = z.object({
  type: z.literal('text'),
  text: z.string(),
})

export const AnalysisRefPartSchema = z.object({
  type: z.literal('ref'),
  fact_id: z.string().min(1),
})

export const AnalysisPartSchema = z.discriminatedUnion('type', [
  AnalysisTextPartSchema,
  AnalysisRefPartSchema,
])

export const FormulaFactIdsSchema = z.record(z.array(z.string())).default({})

export const SourceRowSchema = z.object({
  url: z.string().min(1),
  title: z.string().nullable().optional(),
  source_type: z.string().default('web'),
})

export const UsageSummarySchema = z.object({
  input_tokens: z.number().default(0),
  output_tokens: z.number().default(0),
  reasoning_tokens: z.number().default(0),
})

export const ApprovalRowSchema = z.object({
  proposal_id: z.string().min(1),
  action_type: z.string().min(1),
  summary: z.string().min(1),
  details: z.record(z.unknown()).default({}),
  impact: z.record(z.unknown()).nullable().optional(),
})

/**
 * Log chunk schema for agent activity logs.
 * Part of the "Anti-Dopamine UX" - shows users what the AI is doing.
 * 
 * Used by ThinkingBlock component to display collapsible thinking chain
 * similar to OpenAI's "Thought for Xs" UI pattern.
 */
export const LogChunkSchema = z.object({
  type: z.literal('log'),
  agent: z.enum(['orchestrator', 'scout', 'quant', 'guardian', 'strategist']),
  action: z.string().min(1),
  timestamp: z.number().optional(),
  metadata: z.record(z.unknown()).optional(),
  /** Elapsed time since stream start (milliseconds) */
  elapsed_ms: z.number().optional(),
  /** Pipeline phase for UI grouping */
  phase: z.enum(['init', 'memory', 'tools', 'synthesis', 'complete']).optional(),
})

/**
 * Progress chunk schema for multi-step operations.
 */
export const ProgressChunkSchema = z.object({
  type: z.literal('progress'),
  agent: z.string().min(1),
  step: z.number().min(0),
  total_steps: z.number().min(1),
  message: z.string(),
})

/**
 * Error chunk schema for graceful error handling.
 */
export const ErrorChunkSchema = z.object({
  type: z.literal('error'),
  detail: z.string(),
  code: z
    .enum([
      'rate_limit',
      'timeout',
      'validation_error',
      'external_api_error',
      'internal_error',
    ])
    .optional(),
  recoverable: z.boolean().default(true),
})

/**
 * Data reference schema for citation provenance tracking.
 * Backend injects these; frontend matches by (label, value, source) tuple.
 */
export const DataReferenceSchema = z.object({
  id: z.number(),
  source: z.enum(['quant', 'calc', 'scout']),
  label: z.string(),
  value: z.string(),
  api_endpoint: z.string().nullable().optional(),
  query_timestamp: z.string().nullable().optional(),
  calculation_method: z.string().nullable().optional(),
  raw_fields: z.array(z.string()).nullable().optional(),
  url: z.string().nullable().optional(),
  confidence: z.number().nullable().optional(),
})

export type DataReference = z.infer<typeof DataReferenceSchema>

/**
 * Result chunk schema for final response payload.
 */
export const ResultChunkSchema = z.object({
  type: z.literal('result'),
  markdown: z.string(),
  markdown_compat: z.string().nullable().optional(),
  source_urls: z.array(z.string()).default([]),
  /** LaTeX formulas from Quant calculations (e.g., opportunity_cost, concentration_ratio) */
  formulas: z.record(z.string()).default({}),
  /** Maps formula keys to FactRow ids used in their derivation */
  formula_fact_ids: FormulaFactIdsSchema,
  /** Data source references for citation provenance tracking */
  references: z.array(DataReferenceSchema).default([]),
  /** Structured facts backing the response */
  facts: z.array(FactRowSchema).default([]),
  /** External sources gathered during native tool execution */
  sources: z.array(SourceRowSchema).default([]),
  /** Approval cards for write-intent proposals */
  approvals: z.array(ApprovalRowSchema).default([]),
  /** Final token usage summary when available */
  usage: UsageSummarySchema.nullable().optional(),
  /** End-to-end pipeline duration in milliseconds */
  duration_ms: z.number().nullable().optional(),
  /** Flat structured analysis parts for the new SSE contract */
  parts: z.array(AnalysisPartSchema).nullable().optional(),
  /** Optional stream version for compatibility routing */
  stream_version: z.string().nullable().optional(),
})

/**
 * Text stream chunk schema for token-by-token LLM output.
 * Enables typewriter effect during Strategist synthesis.
 *
 * Frontend: append content to growing markdown buffer, re-render progressively.
 * When ResultChunk arrives, replace accumulated text with final authoritative version.
 */
export const TextStreamChunkSchema = z.object({
  type: z.literal('text_stream'),
  content: z.string(),
})

/**
 * Discriminated union of all streaming chunk types.
 * Uses Zod's discriminatedUnion for efficient parsing.
 */
export const StreamChunkSchema = z.discriminatedUnion('type', [
  LogChunkSchema,
  ProgressChunkSchema,
  ErrorChunkSchema,
  ResultChunkSchema,
  TextStreamChunkSchema,
])

// =============================================================================
// Verification Schemas (Guardian Phase 2)
// =============================================================================

/**
 * A single verified number claim from Guardian verification.
 * Frontend uses these to annotate numbers in the rendered markdown.
 *
 * Field names match backend snake_case JSON wire format (Pydantic).
 */
export const VerifiedClaimSchema = z.object({
  text: z.string(),
  label: z.string(),
  ground_truth: z.union([z.number(), z.string()]),
  source: z.enum(['quant', 'calc', 'scout']),
  match_type: z.enum(['exact', 'fuzzy', 'semantic']),
  confidence: z.number().min(0).max(1),
  reference_id: z.number().nullable().optional(),
  tooltip: z.string(),
})

/**
 * Complete verification result for a markdown response.
 * Returned by POST /agents/verify.
 *
 * Field names match backend snake_case JSON wire format (Pydantic).
 */
export const VerificationMapSchema = z.object({
  claims: z.array(VerifiedClaimSchema),
  total_numbers_found: z.number(),
  total_verified: z.number(),
  total_unverified: z.number(),
  verification_time_ms: z.number(),
  layer_used: z.string().default('deterministic'),
})

// =============================================================================
// TypeScript Types (Inferred from Zod for DRY)
// =============================================================================

export type LogChunk = z.infer<typeof LogChunkSchema>
export type ProgressChunk = z.infer<typeof ProgressChunkSchema>
export type ErrorChunk = z.infer<typeof ErrorChunkSchema>
export type ResultChunk = z.infer<typeof ResultChunkSchema>
export type TextStreamChunk = z.infer<typeof TextStreamChunkSchema>
export type StreamChunk = z.infer<typeof StreamChunkSchema>
export type VerifiedClaim = z.infer<typeof VerifiedClaimSchema>
export type VerificationMap = z.infer<typeof VerificationMapSchema>
export type FactRow = z.infer<typeof FactRowSchema>
export type AnalysisTextPart = z.infer<typeof AnalysisTextPartSchema>
export type AnalysisRefPart = z.infer<typeof AnalysisRefPartSchema>
export type AnalysisPart = z.infer<typeof AnalysisPartSchema>
export type FormulaFactIds = z.infer<typeof FormulaFactIdsSchema>
export type SourceRow = z.infer<typeof SourceRowSchema>
export type UsageSummary = z.infer<typeof UsageSummarySchema>
export type ApprovalRow = z.infer<typeof ApprovalRowSchema>

// =============================================================================
// Stream Parser
// =============================================================================

export interface StreamParserOptions {
  /**
   * Called for each log chunk received.
   */
  onLog?: (chunk: LogChunk) => void

  /**
   * Called for each progress update.
   */
  onProgress?: (chunk: ProgressChunk) => void

  /**
   * Called when the final result is received.
   */
  onResult?: (chunk: ResultChunk) => void

  /**
   * Called for each text stream token during Strategist synthesis.
   * Append chunk.content to growing markdown buffer for typewriter effect.
   */
  onTextStream?: (chunk: TextStreamChunk) => void

  /**
   * Called when an error chunk is received.
   */
  onError?: (chunk: ErrorChunk | SseErrorChunk) => void

  /**
   * Called for any chunk (useful for logging).
   */
  onChunk?: (chunk: StreamChunk) => void

  /**
   * SSE-only: one structured fact available to the client.
   */
  onFact?: (payload: SseFactPayload) => void

  /**
   * SSE-only: reasoning progress update from the Responses API.
   */
  onThinking?: (payload: SseThinkingPayload) => void

  /**
   * SSE-only: tool execution started.
   */
  onToolStart?: (payload: SseToolStartPayload) => void

  /**
   * SSE-only: tool execution completed.
   */
  onToolEnd?: (payload: SseToolEndPayload) => void

  /**
   * SSE-only: append a streamed prose fragment.
   */
  onText?: (payload: SseTextPayload) => void

  /**
   * SSE-only: append a streamed fact reference.
   */
  onRef?: (payload: SseRefPayload) => void

  /**
   * SSE-only: a write proposal is ready for approval.
   */
  onApproval?: (payload: SseApprovalPayload) => void

  /**
   * SSE-only: authoritative terminal flat-parts artifact.
   */
  onDone?: (payload: SseDonePayload) => void

  /**
   * SSE-only: one external source surfaced during streaming.
   */
  onSource?: (payload: SseSourcePayload) => void

  /**
   * SSE-only: low-level event hook for debugging / advanced consumers.
   */
  onEvent?: (event: AnalysisSseEvent) => void

  /**
   * Called when a line fails Zod validation.
   * If not provided, validation errors are logged to console in dev mode.
   */
  onValidationError?: (error: z.ZodError, rawLine: string) => void

  /**
   * Whether to throw on validation errors (default: false).
   * When false, invalid lines are skipped.
   */
  throwOnValidationError?: boolean
}

/**
 * Parse legacy NDJSON streaming response with Zod runtime validation.
 *
 * @example
 * ```typescript
 * const response = await fetch('/agents/chat/stream', { method: 'POST', body })
 *
 * await parseStreamingResponse(response, {
 *   onLog: (chunk) => addToActivityFeed(chunk),
 *   onProgress: (chunk) => updateProgressBar(chunk),
 *   onResult: (chunk) => renderMarkdown(chunk.markdown),
 *   onError: (chunk) => showErrorToast(chunk.detail),
 * })
 * ```
 */
export async function parseStreamingResponse(
  response: Response,
  options: StreamParserOptions
): Promise<void> {
  const { onLog, onProgress, onResult, onError, onChunk, onValidationError, throwOnValidationError = false } = options

  if (!response.ok) {
    throw new Error(`Stream request failed: ${response.status} ${response.statusText}`)
  }

  if (!response.body) {
    throw new Error('Response body is null')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()

      if (done) {
        buffer += decoder.decode()
        // Process any remaining data in buffer
        if (buffer.trim()) {
          processLine(buffer.trim(), options, throwOnValidationError, onValidationError)
        }
        break
      }

      buffer += decoder.decode(value, { stream: true })

      // Process complete lines (NDJSON)
      const lines = buffer.split('\n')
      buffer = lines.pop() || '' // Keep incomplete line in buffer

      for (const line of lines) {
        const trimmed = line.trim()
        if (trimmed) {
          processLine(trimmed, options, throwOnValidationError, onValidationError)
        }
      }
    }
  } finally {
    reader.releaseLock()
  }
}

/**
 * Process a single NDJSON line with Zod validation.
 */
function processLine(
  line: string,
  options: StreamParserOptions,
  throwOnError: boolean,
  onValidationError?: (error: z.ZodError, rawLine: string) => void
): void {
  const { onLog, onProgress, onResult, onTextStream, onError, onChunk } = options

  try {
    const parsed = JSON.parse(line)
    const result = StreamChunkSchema.safeParse(parsed)

    if (!result.success) {
      // Validation failed
      if (onValidationError) {
        onValidationError(result.error, line)
      } else if (import.meta.env?.DEV) {
        console.warn('[StreamParser] Zod validation failed:', result.error.format(), '\nRaw:', line)
      }

      if (throwOnError) {
        throw result.error
      }
      return // Skip invalid chunk
    }

    const chunk = result.data

    // Call generic handler
    onChunk?.(chunk)

    // Call type-specific handlers
    switch (chunk.type) {
      case 'log':
        onLog?.(chunk)
        break
      case 'progress':
        onProgress?.(chunk)
        break
      case 'result':
        onResult?.(chunk)
        break
      case 'text_stream':
        onTextStream?.(chunk)
        break
      case 'error':
        onError?.(chunk)
        break
    }
  } catch (e) {
    if (e instanceof z.ZodError) {
      throw e // Re-throw Zod errors if throwOnError is true
    }
    // JSON parse error
    if (import.meta.env?.DEV) {
      console.warn('[StreamParser] Failed to parse JSON line:', line, e)
    }
    if (throwOnError) {
      throw e
    }
  }
}

export async function parseSseResponse(
  response: Response,
  options: StreamParserOptions
): Promise<void> {
  const { parseSseResponse: parseSse } = await import('./sse')
  await parseSse(response, options)
}

// =============================================================================
// Helper: Create Streaming Request
// =============================================================================

export interface StreamRequestOptions {
  baseUrl?: string
  headers?: Record<string, string>
  signal?: AbortSignal
  accept?: string
}

/**
 * Create a streaming POST request to the chat endpoint.
 *
 * @example
 * ```typescript
 * const response = await createStreamRequest('/agents/chat/stream', {
 *   query: 'Analyze my spending',
 *   session_id: 'xxx',
 * })
 *
 * await parseStreamingResponse(response, { ... })
 * ```
 */
export async function createStreamRequest(
  endpoint: string,
  body: Record<string, unknown>,
  options: StreamRequestOptions = {}
): Promise<Response> {
  const { baseUrl = '', headers = {}, signal, accept = 'application/x-ndjson' } = options

  const response = await fetch(`${baseUrl}${endpoint}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: accept,
      ...headers,
    },
    body: JSON.stringify(body),
    signal,
  })

  return response
}

// =============================================================================
// Convenience Hook: useAgentStream
// =============================================================================

export interface UseAgentStreamOptions extends StreamParserOptions {
  /**
   * Base URL for API requests.
   * @default '' (same origin)
   */
  baseUrl?: string

  /**
   * Authorization token.
   */
  token?: string
}

/**
 * Stream a chat request with full Zod validation.
 *
 * This is a utility function (not a React hook) that can be called
 * from within React components or other contexts.
 *
 * @example
 * ```typescript
 * await streamAgentChat({
 *   endpoint: '/agents/chat/v3/stream',
 *   body: { query: 'What should I invest in?', session_id: 'xxx' },
 *   token: 'Bearer yyy',
 *   onLog: (log) => setLogs((prev) => [...prev, log]),
 *   onResult: (result) => setResult(result.markdown),
 * })
 * ```
 */
export async function streamAgentChat(options: {
  endpoint: string
  body: Record<string, unknown>
  token?: string
  baseUrl?: string
  signal?: AbortSignal
} & StreamParserOptions): Promise<void> {
  const { endpoint, body, token, baseUrl, signal, ...parserOptions } = options
  const resolvedToken = token ?? getAuthToken()
  const resolvedBaseUrl = baseUrl ?? getApiBaseUrl()
  const wantsSse = endpoint.endsWith('/sse')

  const headers: Record<string, string> = {}
  if (resolvedToken) {
    headers.Authorization = resolvedToken.startsWith('Bearer ')
      ? resolvedToken
      : `Bearer ${resolvedToken}`
  }

  const response = await createStreamRequest(endpoint, body, {
    baseUrl: resolvedBaseUrl,
    headers,
    signal,
    accept: wantsSse ? 'text/event-stream' : 'application/x-ndjson',
  })

  const contentType = response.headers.get('content-type') ?? ''
  const isSseResponse = wantsSse || contentType.includes('text/event-stream')

  if (isSseResponse) {
    await parseSseResponse(response, parserOptions)
    return
  }

  await parseStreamingResponse(response, parserOptions)
}

export type {
  AnalysisSseEvent,
  SseDonePayload,
  SseErrorChunk,
  SseErrorPayload,
  SseFactPayload,
  SseRefPayload,
  SseApprovalPayload,
  SseSourcePayload,
  SseTextPayload,
  SseThinkingPayload,
  SseToolEndPayload,
  SseToolStartPayload,
  SseParserOptions,
} from './sse'

