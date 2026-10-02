// Shared renderer/Electron event boundary. Preserve diagnostics; remove credentials
// and bulk payloads. Consent is checked by each SDK's beforeSend owner.
type RecordValue = Record<string, unknown>
export interface SentryHint {
  originalException?: unknown
  attachments?: unknown[]
}
const providers = new Set(['qwen', 'deepseek', 'glm', 'gemini', 'xai', 'openai', 'anthropic'])

const httpCodes: Record<number, string> = {
  400: 'invalid_request',
  401: 'authentication_failed',
  402: 'payment_required',
  403: 'permission_denied',
  404: 'not_found',
  408: 'request_timeout',
  409: 'conflict',
  422: 'invalid_request',
  429: 'rate_limited',
}

const systemCodes = new Set([
  'EACCES',
  'EPERM',
  'ENOENT',
  'ENOSPC',
  'EMFILE',
  'EIO',
  'EPIPE',
  'EADDRINUSE',
  'ECONNREFUSED',
  'ECONNRESET',
  'ENOTFOUND',
  'ETIMEDOUT',
  'ERR_CONNECTION_REFUSED',
  'ERR_NETWORK_CHANGED',
  'ERR_INTERNET_DISCONNECTED',
])
function record(value: unknown): RecordValue {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as RecordValue)
    : {}
}
function status(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isInteger(value) && value >= 100 && value <= 599
    ? value
    : undefined
}
function diagnose(value: unknown): RecordValue {
  const error = record(value)
  const httpStatus = status(error.status ?? error.statusCode ?? error.status_code)
  if (httpStatus)
    return {
      error_code:
        httpCodes[httpStatus] ?? (httpStatus >= 500 ? 'upstream_server_error' : 'http_error'),
      http_status: httpStatus,
      ...(typeof error.provider === 'string' && providers.has(error.provider)
        ? { provider: error.provider }
        : {}),
    }
  if (typeof error.code === 'string' && systemCodes.has(error.code))
    return { error_code: error.code }
  const name = error.name ?? error.type
  if (name === 'AbortError') return { error_code: 'operation_aborted' }
  if (name === 'TimeoutError') return { error_code: 'timeout' }
  if (name === 'ValidationError' || name === 'ZodError') return { error_code: 'validation_error' }
  const message = error.message ?? error.value
  if (typeof message === 'string') {
    // Add a stable category without replacing the original exception text.
    if (/^Cannot (read|set) propert(?:y|ies) of (undefined|null)/.test(message))
      return { error_code: 'null_property_access' }
    if (
      /^(Failed to fetch|NetworkError when attempting to fetch resource\.?|Load failed)$/.test(
        message
      )
    )
      return { error_code: 'network_error' }
    if (/^(Loading chunk \S+ failed|Failed to fetch dynamically imported module:)/.test(message))
      return { error_code: 'chunk_load_failed' }
    if (/^Maximum call stack size exceeded$/.test(message)) return { error_code: 'stack_overflow' }
  }
  return {}
}

const secretKey =
  /^(?:authorization|proxy[-_]authorization|cookie|cookies|set[-_]cookie|password|passwd|secret|client[-_]?secret|(?:x[-_])?api[-_]?key|access[-_]?token|refresh[-_]?token|id[-_]?token|token|auth|csrf[-_]?token|sessionid|credential[s]?|private[-_]?key)$/i
const bulkKeys = new Set([
  'vars',
  'rawData',
  'raw_data',
  'body',
  'request_body',
  'response_body',
  'prompt',
  'completion',
  'messages',
  'attachments',
  'gen_ai.input.messages',
  'gen_ai.output.messages',
  'gen_ai.tool.call.arguments',
  'gen_ai.tool.call.result',
])

function redactText(value: string): string {
  return value
    .replace(/\b(Bearer|Basic)\s+[A-Za-z0-9._~+\/=-]+/gi, '$1 [Filtered]')
    .replace(/\bsk-[A-Za-z0-9_-]+/g, '[Filtered]')
    .replace(/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/g, '[Filtered]')
    .replace(/([a-z][a-z0-9+.-]*:\/\/)[^\s/@]+:[^\s/@]+@/gi, '$1[Filtered]@')
    .replace(
      /((?:password|passwd|(?:x[_-])?api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|client[_-]?secret|token|secret|authorization|(?:set[-_])?cookie)["']?\s*[:=]\s*)(?:"[^"\n]*"|'[^'\n]*'|[^\s&,;"'<>}]+)/gi,
      '$1[Filtered]'
    )
}

function redact(value: unknown, seen = new WeakSet<object>()): unknown {
  if (typeof value === 'string') return redactText(value)
  if (!value || typeof value !== 'object') return value
  if (seen.has(value)) return '[Circular]'
  seen.add(value)
  const result = Array.isArray(value)
    ? value.map((entry) => redact(entry, seen))
    : Object.fromEntries(
        Object.entries(value).flatMap(([key, entry]) => {
          if (bulkKeys.has(key)) return []
          return [[key, secretKey.test(key) ? '[Filtered]' : redact(entry, seen)]]
        })
      )
  seen.delete(value)
  return result
}

export function scrubSentryEvent(event: RecordValue, hint: SentryHint = {}): RecordValue {
  hint.attachments = []
  // Request bodies and local variables are not needed to preserve the exception.
  const request = record(event.request)
  delete request.data
  delete request.cookies
  const chain: RecordValue[] = []
  let cause = hint.originalException
  const seen = new Set<unknown>()
  while (cause && !seen.has(cause)) {
    seen.add(cause)
    chain.unshift(record(cause))
    cause = record(cause).cause
  }
  const diagnosis = chain.map(diagnose).find((entry) => entry.error_code)
  event.tags = { ...diagnosis, ...record(event.tags) }
  if (chain.length) {
    event.contexts = {
      ...record(event.contexts),
      exception_details: {
        exceptions: chain.map((error) => ({
          ...error,
          // Explicitly retain API error responses, not outgoing business bodies.
          api_error: error.body,
          validation_issues: record(error.zodError).issues,
          cause: undefined,
        })),
      },
    }
  }
  return redact(event) as RecordValue
}

/** Log body is diagnostic text; keep it while scrubbing structured attributes. */
export function scrubSentryLog<T extends { message: string; attributes?: RecordValue }>(log: T): T {
  return { ...log, message: redactText(log.message), attributes: redact(log.attributes) as RecordValue }
}
