import { z } from 'zod'

import {
  AnalysisPartSchema,
  FactRowSchema,
  LogChunkSchema,
  SourceRowSchema,
  UsageSummarySchema,
} from './streaming'

export const SseFactPayloadSchema = z.object({
  fact: FactRowSchema,
})

export const SseThinkingPayloadSchema = z.object({
  reasoning_tokens: z.number().min(0).default(0),
  text: z.string().nullable().optional(),
})

export const SseToolStartPayloadSchema = z.object({
  call_id: z.string().min(1),
  tool_name: z.string().min(1),
  is_native: z.boolean(),
})

export const SseToolEndPayloadSchema = z.object({
  call_id: z.string().min(1),
  tool_name: z.string().min(1),
  summary: z.string().min(1),
  duration_ms: z.number().min(0),
  evidence: z.array(FactRowSchema).nullable().optional(),
})

export const SseRefPayloadSchema = z.object({
  fact_id: z.string().min(1),
})

export const SseApprovalPayloadSchema = z.object({
  proposal_id: z.string().min(1),
  action_type: z.string().min(1),
  summary: z.string().min(1),
  details: z.record(z.unknown()).default({}),
  impact: z.record(z.unknown()).nullable().optional(),
})

export const SseTextPayloadSchema = z.object({
  text: z.string(),
})

export const SseSourcePayloadSchema = SourceRowSchema

export const SseDonePayloadSchema = z.object({
  response_id: z.string().min(1),
  parts: z.array(AnalysisPartSchema).default([]),
  facts: z.array(FactRowSchema).default([]),
  sources: z.array(SourceRowSchema).default([]),
  approvals: z.array(SseApprovalPayloadSchema).default([]),
  usage: UsageSummarySchema,
  duration_ms: z.number().min(0),
  formulas: z.record(z.string()).default({}),
  formula_fact_ids: z.record(z.array(z.string())).default({}),
  stream_version: z.string().min(1),
  markdown_compat: z.string().nullable().optional(),
})

export const SseErrorPayloadSchema = z.object({
  detail: z.string().min(1),
  code: z.string().nullable().optional(),
  recoverable: z.boolean().default(true),
})

export const SseErrorChunkSchema = z.object({
  type: z.literal('error'),
  detail: z.string().min(1),
  code: z.string().nullable().optional(),
  recoverable: z.boolean().default(true),
})

export type SseFactPayload = z.infer<typeof SseFactPayloadSchema>
export type SseThinkingPayload = z.infer<typeof SseThinkingPayloadSchema>
export type SseToolStartPayload = z.infer<typeof SseToolStartPayloadSchema>
export type SseToolEndPayload = z.infer<typeof SseToolEndPayloadSchema>
export type SseRefPayload = z.infer<typeof SseRefPayloadSchema>
export type SseApprovalPayload = z.infer<typeof SseApprovalPayloadSchema>
export type SseTextPayload = z.infer<typeof SseTextPayloadSchema>
export type SseSourcePayload = z.infer<typeof SseSourcePayloadSchema>
export type SseDonePayload = z.infer<typeof SseDonePayloadSchema>
export type SseErrorPayload = z.infer<typeof SseErrorPayloadSchema>
export type SseErrorChunk = z.infer<typeof SseErrorChunkSchema>

export type AnalysisSseEvent =
  | { event: 'log'; data: z.infer<typeof LogChunkSchema> }
  | { event: 'fact'; data: SseFactPayload }
  | { event: 'thinking'; data: SseThinkingPayload }
  | { event: 'tool_start'; data: SseToolStartPayload }
  | { event: 'tool_end'; data: SseToolEndPayload }
  | { event: 'text'; data: SseTextPayload }
  | { event: 'ref'; data: SseRefPayload }
  | { event: 'approval'; data: SseApprovalPayload }
  | { event: 'source'; data: SseSourcePayload }
  | { event: 'done'; data: SseDonePayload }
  | { event: 'error'; data: SseErrorChunk }

export interface SseParserOptions {
  onLog?: (chunk: z.infer<typeof LogChunkSchema>) => void
  onFact?: (payload: SseFactPayload) => void
  onThinking?: (payload: SseThinkingPayload) => void
  onToolStart?: (payload: SseToolStartPayload) => void
  onToolEnd?: (payload: SseToolEndPayload) => void
  onText?: (payload: SseTextPayload) => void
  onRef?: (payload: SseRefPayload) => void
  onApproval?: (payload: SseApprovalPayload) => void
  onSource?: (payload: SseSourcePayload) => void
  onDone?: (payload: SseDonePayload) => void
  onError?: (chunk: SseErrorChunk) => void
  onEvent?: (event: AnalysisSseEvent) => void
  onValidationError?: (error: z.ZodError, rawFrame: string) => void
  throwOnValidationError?: boolean
}

const splitFrames = (buffer: string): { frames: string[]; remaining: string } => {
  const frames: string[] = []
  let normalized = buffer.replace(/\r\n/g, '\n')
  let separatorIndex = normalized.indexOf('\n\n')

  while (separatorIndex >= 0) {
    frames.push(normalized.slice(0, separatorIndex))
    normalized = normalized.slice(separatorIndex + 2)
    separatorIndex = normalized.indexOf('\n\n')
  }

  return {
    frames,
    remaining: normalized,
  }
}

const parseFrame = (rawFrame: string): { event: string; data: string } | null => {
  const lines = rawFrame
    .split('\n')
    .map((line) => line.trimEnd())
    .filter((line) => !line.startsWith(':'))

  if (lines.length === 0) {
    return null
  }

  let event = 'message'
  const dataLines: string[] = []

  for (const line of lines) {
    if (line.startsWith('event:')) {
      event = line.slice('event:'.length).trim()
      continue
    }

    if (line.startsWith('data:')) {
      dataLines.push(line.slice('data:'.length).trimStart())
    }
  }

  if (!dataLines.length) {
    return null
  }

  return {
    event,
    data: dataLines.join('\n'),
  }
}

const validateSseEvent = (event: string, payload: unknown): AnalysisSseEvent | null => {
  switch (event) {
    case 'log':
      return {
        event: 'log',
        data: LogChunkSchema.parse(payload),
      }
    case 'fact':
      return {
        event: 'fact',
        data: SseFactPayloadSchema.parse(payload),
      }
    case 'thinking':
      return {
        event: 'thinking',
        data: SseThinkingPayloadSchema.parse(payload),
      }
    case 'tool_start':
      return {
        event: 'tool_start',
        data: SseToolStartPayloadSchema.parse(payload),
      }
    case 'tool_end':
      return {
        event: 'tool_end',
        data: SseToolEndPayloadSchema.parse(payload),
      }
    case 'text':
      return {
        event: 'text',
        data: SseTextPayloadSchema.parse(payload),
      }
    case 'ref':
      return {
        event: 'ref',
        data: SseRefPayloadSchema.parse(payload),
      }
    case 'approval':
      return {
        event: 'approval',
        data: SseApprovalPayloadSchema.parse(payload),
      }
    case 'source':
      return {
        event: 'source',
        data: SseSourcePayloadSchema.parse(payload),
      }
    case 'done':
      return {
        event: 'done',
        data: SseDonePayloadSchema.parse(payload),
      }
    case 'error': {
      const parsed = SseErrorPayloadSchema.parse(payload)
      return {
        event: 'error',
        data: SseErrorChunkSchema.parse({
          type: 'error',
          detail: parsed.detail,
          code: parsed.code ?? undefined,
          recoverable: parsed.recoverable,
        }),
      }
    }
    default:
      if (import.meta.env?.DEV) {
        console.warn('[SseParser] Ignoring unsupported event:', event)
      }
      return null
  }
}

function processFrame(
  rawFrame: string,
  options: SseParserOptions,
  throwOnError: boolean,
  onValidationError?: (error: z.ZodError, rawFrame: string) => void
): void {
  const parsedFrame = parseFrame(rawFrame)

  if (!parsedFrame) {
    return
  }

  try {
    const payload = JSON.parse(parsedFrame.data)
    const parsedEvent = validateSseEvent(parsedFrame.event, payload)

    if (!parsedEvent) {
      return
    }

    options.onEvent?.(parsedEvent)

    switch (parsedEvent.event) {
      case 'log':
        options.onLog?.(parsedEvent.data)
        break
      case 'fact':
        options.onFact?.(parsedEvent.data)
        break
      case 'thinking':
        options.onThinking?.(parsedEvent.data)
        break
      case 'tool_start':
        options.onToolStart?.(parsedEvent.data)
        break
      case 'tool_end':
        options.onToolEnd?.(parsedEvent.data)
        break
      case 'text':
        options.onText?.(parsedEvent.data)
        break
      case 'ref':
        options.onRef?.(parsedEvent.data)
        break
      case 'approval':
        options.onApproval?.(parsedEvent.data)
        break
      case 'source':
        options.onSource?.(parsedEvent.data)
        break
      case 'done':
        options.onDone?.(parsedEvent.data)
        break
      case 'error':
        options.onError?.(parsedEvent.data)
        break
    }
  } catch (error) {
    if (error instanceof z.ZodError) {
      if (onValidationError) {
        onValidationError(error, rawFrame)
      } else if (import.meta.env?.DEV) {
        console.warn('[SseParser] Zod validation failed:', error.format(), '\nRaw:', rawFrame)
      }

      if (throwOnError) {
        throw error
      }
      return
    }

    if (import.meta.env?.DEV) {
      console.warn('[SseParser] Failed to parse SSE frame:', rawFrame, error)
    }

    if (throwOnError) {
      throw error
    }
  }
}

export async function parseSseResponse(
  response: Response,
  options: SseParserOptions
): Promise<void> {
  const { onValidationError, throwOnValidationError = false } = options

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
        const { frames, remaining } = splitFrames(buffer)

        for (const frame of frames) {
          if (frame.trim()) {
            processFrame(frame, options, throwOnValidationError, onValidationError)
          }
        }

        if (remaining.trim()) {
          processFrame(remaining, options, throwOnValidationError, onValidationError)
        }

        break
      }

      buffer += decoder.decode(value, { stream: true })
      const { frames, remaining } = splitFrames(buffer)
      buffer = remaining

      for (const frame of frames) {
        if (frame.trim()) {
          processFrame(frame, options, throwOnValidationError, onValidationError)
        }
      }
    }
  } finally {
    reader.releaseLock()
  }
}
