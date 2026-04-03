/**
 * Streaming API helpers for the SSE-only chat runtime.
 */

import { z } from 'zod'

import { getApiBaseUrl, getAuthToken } from './runtime'
import type { SseParserOptions } from './sse'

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

export const LogChunkSchema = z.object({
  type: z.literal('log'),
  agent: z.enum(['orchestrator', 'scout', 'quant', 'guardian', 'strategist']),
  action: z.string().min(1),
  timestamp: z.number().optional(),
  metadata: z.record(z.unknown()).optional(),
  elapsed_ms: z.number().optional(),
  phase: z.enum(['init', 'memory', 'tools', 'synthesis', 'complete']).optional(),
})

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

export const VerifiedClaimSchema = z.object({
  fact_id: z.string().min(1),
  label: z.string(),
  source: z.enum(['quant', 'calc', 'scout']),
  display_value: z.string().min(1),
  numeric_value: z.number().nullable().optional(),
  unit: z.string().nullable().optional(),
  match_type: z.enum(['exact', 'fuzzy']),
  confidence: z.number().min(0).max(1),
  tooltip: z.string(),
})

export const VerificationMapSchema = z.object({
  claims: z.array(VerifiedClaimSchema),
  issues: z.array(
    z.object({
      severity: z.enum(['info', 'warning', 'error']),
      message: z.string().min(1),
      evidence_id: z.string().nullable().optional(),
    })
  ),
})

export type LogChunk = z.infer<typeof LogChunkSchema>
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
export type DataReference = z.infer<typeof DataReferenceSchema>
export type StreamParserOptions = SseParserOptions

export async function parseSseResponse(
  response: Response,
  options: StreamParserOptions
): Promise<void> {
  const { parseSseResponse: parseSse } = await import('./sse')
  await parseSse(response, options)
}

export interface StreamRequestOptions {
  baseUrl?: string
  headers?: Record<string, string>
  signal?: AbortSignal
  accept?: string
}

export async function createStreamRequest(
  endpoint: string,
  body: Record<string, unknown>,
  options: StreamRequestOptions = {}
): Promise<Response> {
  const { baseUrl = '', headers = {}, signal, accept = 'text/event-stream' } = options

  return fetch(`${baseUrl}${endpoint}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: accept,
      ...headers,
    },
    body: JSON.stringify(body),
    signal,
  })
}

export interface UseAgentStreamOptions extends StreamParserOptions {
  baseUrl?: string
  token?: string
}

export async function streamAgentChat(
  options: {
    endpoint: string
    body: Record<string, unknown>
    token?: string
    baseUrl?: string
    signal?: AbortSignal
  } & StreamParserOptions
): Promise<void> {
  const { endpoint, body, token, baseUrl, signal, ...parserOptions } = options
  const resolvedToken = token ?? getAuthToken()
  const resolvedBaseUrl = baseUrl ?? getApiBaseUrl()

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
    accept: 'text/event-stream',
  })

  await parseSseResponse(response, parserOptions)
}

export type {
  AnalysisSseEvent,
  AnswerDeltaEvent,
  ArtifactEvent,
  ArtifactPayload,
  EvidencePayload,
  EvidenceRecord,
  PhaseEvent,
  ProvenanceLocator,
  ProvenanceRecord,
  RetrievalEvent,
  RetrievalItem,
  RunCompletedEvent,
  RunError,
  RunFailedEvent,
  RunOutput,
  RunStartedEvent,
  RuntimeStreamEvent,
  SseParserOptions,
  TokenUsage,
  ToolCallEvent,
  ToolPermissionRequestEvent,
  ToolPermissionResolvedEvent,
  ToolResultEvent,
  VerificationEvent,
  VerificationIssue,
} from './sse'
