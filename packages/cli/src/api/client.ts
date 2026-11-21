import fs from 'node:fs'
import createClient from 'openapi-fetch'

import {
  type AnswerDocument,
  type RuntimeStreamEvent,
  safeParseRuntimeStreamEvent,
} from '@vestry/runtime-contracts'
import type { paths } from '@vestry/runtime-contracts/openapi'
import type { CliConfig } from '../config'

export type {
  AnswerDocument,
  ArtifactPayload,
  AttributionGraphSnapshot,
  JsonValue,
  RunOutput,
  RuntimeStreamEvent,
} from '@vestry/runtime-contracts'

export interface RequestOptions {
  query?: Record<string, unknown>
  path?: Record<string, string | number>
  body?: unknown
}

type AnalysisSseEnvelope<Payload extends RuntimeStreamEvent> = Payload extends RuntimeStreamEvent
  ? { event: Payload['event']; data: Payload }
  : never

export type AnalysisSseEvent = AnalysisSseEnvelope<RuntimeStreamEvent>

/** Terminal-friendly rendering keeps the server-authored attributed document intact. */
export const renderAnswerDocument = (document: AnswerDocument): string => document.plain_text

interface ParsedSseFrame {
  event: string
  data: string
}

const splitSseFrames = (buffer: string): { frames: string[]; remaining: string } => {
  const frames: string[] = []
  let normalized = buffer.replace(/\r\n/g, '\n')
  let separatorIndex = normalized.indexOf('\n\n')

  while (separatorIndex >= 0) {
    frames.push(normalized.slice(0, separatorIndex))
    normalized = normalized.slice(separatorIndex + 2)
    separatorIndex = normalized.indexOf('\n\n')
  }

  return { frames, remaining: normalized }
}

const parseSseFrame = (rawFrame: string): ParsedSseFrame | null => {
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

  return { event, data: dataLines.join('\n') }
}

const parseAnalysisSseFrame = (rawFrame: string): AnalysisSseEvent | null => {
  const parsedFrame = parseSseFrame(rawFrame)
  if (!parsedFrame) return null

  let payload: unknown
  try {
    payload = JSON.parse(parsedFrame.data) as unknown
  } catch {
    return null
  }

  const parsed = safeParseRuntimeStreamEvent(payload)
  if (!parsed.success || parsedFrame.event !== parsed.data.event) {
    return null
  }

  return {
    event: parsed.data.event,
    data: parsed.data,
  } as AnalysisSseEvent
}

export function parseAnalysisSseFrames(buffer: string): {
  events: AnalysisSseEvent[]
  remaining: string
} {
  const { frames, remaining } = splitSseFrames(buffer)
  const events = frames.flatMap((frame) => {
    const parsed = parseAnalysisSseFrame(frame)
    return parsed ? [parsed] : []
  })
  return { events, remaining }
}

export class ApiClientError extends Error {
  status: number
  payload: unknown

  constructor(status: number, message: string, payload?: unknown) {
    super(message)
    this.status = status
    this.payload = payload
    this.name = 'ApiClientError'
  }
}

export class ApiClient {
  private readonly config: CliConfig
  private readonly client: ReturnType<typeof createClient<paths>>

  constructor(config: CliConfig) {
    this.config = config
    this.client = createClient<paths>({
      baseUrl: config.apiUrl,
      headers: this.buildHeaders(),
    })
  }

  getConfig(): CliConfig {
    return this.config
  }

  private buildHeaders(
    extra?: Record<string, string>,
    options?: { json?: boolean }
  ): Record<string, string> {
    const headers: Record<string, string> = {}
    if (options?.json !== false) {
      headers['Content-Type'] = 'application/json'
    }
    if (this.config.token) {
      headers.Authorization = `Bearer ${this.config.token}`
    }
    return { ...headers, ...(extra || {}) }
  }

  private adminMutationHeaders(path: string): Record<string, string> | undefined {
    return path === '/admin' || path.startsWith('/admin/') ? { 'X-Vestry-Admin': '1' } : undefined
  }

  private toErrorMessage(status: number, payload: unknown): string {
    if (typeof payload === 'object' && payload !== null && 'detail' in payload) {
      return String((payload as { detail: unknown }).detail)
    }
    return `API Error ${status}`
  }

  private toNetworkError(error: unknown): ApiClientError {
    const detail = error instanceof Error ? error.message : String(error)
    return new ApiClientError(
      0,
      'Network request failed. Verify API URL and server availability.',
      {
        detail,
      }
    )
  }

  private async execute<T>(fn: () => Promise<T>): Promise<T> {
    try {
      return await fn()
    } catch (error) {
      if (error instanceof ApiClientError) {
        throw error
      }
      throw this.toNetworkError(error)
    }
  }

  private ensureAuth(): void {
    if (!this.config.token) {
      throw new ApiClientError(
        401,
        'Missing API token. Set VESTRY_API_TOKEN or run `vestry auth set --token <token>`.'
      )
    }
  }

  async get(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth()
    return this.execute(async () => {
      const { data, error, response } = await this.client.GET(
        path as never,
        {
          params: {
            query: (options?.query ?? {}) as never,
            path: (options?.path ?? {}) as never,
          },
        } as never
      )
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined))
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        )
      }
      return data
    })
  }

  async post(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth()
    return this.execute(async () => {
      const { data, error, response } = await this.client.POST(
        path as never,
        {
          params: {
            query: (options?.query ?? {}) as never,
            path: (options?.path ?? {}) as never,
          },
          headers: this.buildHeaders(this.adminMutationHeaders(path)) as never,
          body: options?.body as never,
        } as never
      )
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined))
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        )
      }
      return data
    })
  }

  async put(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth()
    return this.execute(async () => {
      const { data, error, response } = await this.client.PUT(
        path as never,
        {
          params: {
            query: (options?.query ?? {}) as never,
            path: (options?.path ?? {}) as never,
          },
          headers: this.buildHeaders(this.adminMutationHeaders(path)) as never,
          body: options?.body as never,
        } as never
      )
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined))
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        )
      }
      return data
    })
  }

  async patch(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth()
    return this.execute(async () => {
      const { data, error, response } = await this.client.PATCH(
        path as never,
        {
          params: {
            query: (options?.query ?? {}) as never,
            path: (options?.path ?? {}) as never,
          },
          headers: this.buildHeaders(this.adminMutationHeaders(path)) as never,
          body: options?.body as never,
        } as never
      )
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined))
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        )
      }
      return data
    })
  }

  async delete(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth()
    return this.execute(async () => {
      const { data, error, response } = await this.client.DELETE(
        path as never,
        {
          params: {
            query: (options?.query ?? {}) as never,
            path: (options?.path ?? {}) as never,
          },
          headers: this.buildHeaders(this.adminMutationHeaders(path)) as never,
          body: options?.body as never,
        } as never
      )
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined))
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        )
      }
      return data
    })
  }

  async postMultipart(
    path: string,
    fileField: string,
    filePath: string,
    fields?: Record<string, string>,
    extraHeaders?: Record<string, string>
  ): Promise<unknown> {
    this.ensureAuth()
    return this.execute(async () => {
      const form = new FormData()
      const blob = new Blob([fs.readFileSync(filePath)])
      form.append(fileField, blob, filePath.split('/').pop() ?? 'upload.csv')
      for (const [key, value] of Object.entries(fields ?? {})) {
        form.append(key, value)
      }

      const headers = this.buildHeaders(this.adminMutationHeaders(path), {
        json: false,
      })
      if (extraHeaders) {
        for (const [key, value] of Object.entries(extraHeaders)) {
          headers[key] = value
        }
      }

      const response = await fetch(`${this.config.apiUrl}${path}`, {
        method: 'POST',
        headers,
        body: form,
      })

      const payload = await response.json().catch(async () => ({ detail: await response.text() }))
      if (!response.ok) {
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        )
      }
      return payload
    })
  }

  async streamNdjson(
    path: string,
    body: unknown,
    onChunk: (chunk: unknown) => void
  ): Promise<void> {
    this.ensureAuth()
    await this.execute(async () => {
      const response = await fetch(`${this.config.apiUrl}${path}`, {
        method: 'POST',
        headers: this.buildHeaders(),
        body: JSON.stringify(body),
      })

      if (!response.ok) {
        const payload = await response.text().catch(() => '')
        throw new ApiClientError(response.status, payload || `API Error ${response.status}`)
      }

      if (!response.body) {
        throw new ApiClientError(500, 'Streaming response had no body')
      }

      const decoder = new TextDecoder()
      const reader = response.body.getReader()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() ?? ''
        for (const line of lines) {
          const trimmed = line.trim()
          if (!trimmed) continue
          try {
            onChunk(JSON.parse(trimmed))
          } catch {
            onChunk({ type: 'raw', data: trimmed })
          }
        }
      }

      const tail = buffer.trim()
      if (tail) {
        try {
          onChunk(JSON.parse(tail))
        } catch {
          onChunk({ type: 'raw', data: tail })
        }
      }
    })
  }

  async streamSse(
    path: string,
    body: unknown,
    onEvent: (event: AnalysisSseEvent) => void
  ): Promise<void> {
    this.ensureAuth()
    await this.execute(async () => {
      const response = await fetch(`${this.config.apiUrl}${path}`, {
        method: 'POST',
        headers: this.buildHeaders({ Accept: 'text/event-stream' }),
        body: JSON.stringify(body),
      })

      if (!response.ok) {
        const payload = await response.text().catch(() => '')
        throw new ApiClientError(response.status, payload || `API Error ${response.status}`)
      }

      if (!response.body) {
        throw new ApiClientError(500, 'Streaming response had no body')
      }

      const decoder = new TextDecoder()
      const reader = response.body.getReader()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) {
          buffer += decoder.decode()
          const parsed = parseAnalysisSseFrames(buffer)
          buffer = parsed.remaining
          for (const event of parsed.events) {
            onEvent(event)
          }

          const tail = buffer.trim()
          if (tail) {
            const lastEvent = parseAnalysisSseFrame(tail)
            if (lastEvent) {
              onEvent(lastEvent)
            }
          }
          break
        }

        buffer += decoder.decode(value, { stream: true })
        const parsed = parseAnalysisSseFrames(buffer)
        buffer = parsed.remaining

        for (const event of parsed.events) {
          onEvent(event)
        }
      }
    })
  }
}
