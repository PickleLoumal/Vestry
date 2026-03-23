import { z } from 'zod'

import {
  FactRowSchema,
  LogChunkSchema,
  NarrativeBlockTypeSchema,
  NarrativeDocumentSchema,
} from './streaming'

export const SseFactUpsertPayloadSchema = z.object({
  fact: FactRowSchema,
})

export const SseNarrativeOpenPayloadSchema = z.object({
  block_id: z.string().min(1),
  block_type: NarrativeBlockTypeSchema,
})

export const SseNarrativeTextPayloadSchema = z.object({
  block_id: z.string().min(1),
  text: z.string(),
})

export const SseNarrativeFactPayloadSchema = z.object({
  block_id: z.string().min(1),
  fact_id: z.string().min(1),
})

export const SseNarrativeClosePayloadSchema = z.object({
  block_id: z.string().min(1),
})

export const SseDocumentCommitPayloadSchema = z.object({
  document: NarrativeDocumentSchema.default({ blocks: [] }),
  facts: z.array(FactRowSchema).default([]),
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

export type SseFactUpsertPayload = z.infer<typeof SseFactUpsertPayloadSchema>
export type SseNarrativeOpenPayload = z.infer<typeof SseNarrativeOpenPayloadSchema>
export type SseNarrativeTextPayload = z.infer<typeof SseNarrativeTextPayloadSchema>
export type SseNarrativeFactPayload = z.infer<typeof SseNarrativeFactPayloadSchema>
export type SseNarrativeClosePayload = z.infer<typeof SseNarrativeClosePayloadSchema>
export type SseDocumentCommitPayload = z.infer<typeof SseDocumentCommitPayloadSchema>
export type SseErrorPayload = z.infer<typeof SseErrorPayloadSchema>
export type SseErrorChunk = z.infer<typeof SseErrorChunkSchema>

export type AnalysisSseEvent =
  | { event: 'log'; data: z.infer<typeof LogChunkSchema> }
  | { event: 'fact_upsert'; data: SseFactUpsertPayload }
  | { event: 'narrative_open'; data: SseNarrativeOpenPayload }
  | { event: 'narrative_text'; data: SseNarrativeTextPayload }
  | { event: 'narrative_fact'; data: SseNarrativeFactPayload }
  | { event: 'narrative_close'; data: SseNarrativeClosePayload }
  | { event: 'document_commit'; data: SseDocumentCommitPayload }
  | { event: 'error'; data: SseErrorChunk }

export interface SseParserOptions {
  onLog?: (chunk: z.infer<typeof LogChunkSchema>) => void
  onFactUpsert?: (payload: SseFactUpsertPayload) => void
  onNarrativeOpen?: (payload: SseNarrativeOpenPayload) => void
  onNarrativeText?: (payload: SseNarrativeTextPayload) => void
  onNarrativeFact?: (payload: SseNarrativeFactPayload) => void
  onNarrativeClose?: (payload: SseNarrativeClosePayload) => void
  onDocumentCommit?: (payload: SseDocumentCommitPayload) => void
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
    case 'fact_upsert':
      return {
        event: 'fact_upsert',
        data: SseFactUpsertPayloadSchema.parse(payload),
      }
    case 'narrative_open':
      return {
        event: 'narrative_open',
        data: SseNarrativeOpenPayloadSchema.parse(payload),
      }
    case 'narrative_text':
      return {
        event: 'narrative_text',
        data: SseNarrativeTextPayloadSchema.parse(payload),
      }
    case 'narrative_fact':
      return {
        event: 'narrative_fact',
        data: SseNarrativeFactPayloadSchema.parse(payload),
      }
    case 'narrative_close':
      return {
        event: 'narrative_close',
        data: SseNarrativeClosePayloadSchema.parse(payload),
      }
    case 'document_commit':
      return {
        event: 'document_commit',
        data: SseDocumentCommitPayloadSchema.parse(payload),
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
      case 'fact_upsert':
        options.onFactUpsert?.(parsedEvent.data)
        break
      case 'narrative_open':
        options.onNarrativeOpen?.(parsedEvent.data)
        break
      case 'narrative_text':
        options.onNarrativeText?.(parsedEvent.data)
        break
      case 'narrative_fact':
        options.onNarrativeFact?.(parsedEvent.data)
        break
      case 'narrative_close':
        options.onNarrativeClose?.(parsedEvent.data)
        break
      case 'document_commit':
        options.onDocumentCommit?.(parsedEvent.data)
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
