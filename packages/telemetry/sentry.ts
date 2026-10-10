// Shared renderer/Electron diagnostics. Preserve content and the SDK exception graph.
type RecordValue = Record<string, unknown>

export interface DiagnosticUser {
  id: string
  username: string
  name?: string
}

// The IPC boundary accepts only the same identity fields as the renderer SDK.
export function parseDiagnosticUser(value: unknown): DiagnosticUser | null {
  if (value === null) return null
  const user = record(value)
  if (
    typeof user.id !== 'string' ||
    !user.id ||
    typeof user.username !== 'string' ||
    (user.name !== undefined && typeof user.name !== 'string')
  ) {
    throw new Error('Invalid diagnostic user')
  }
  return {
    id: user.id,
    username: user.username,
    ...(user.name ? { name: user.name } : {}),
  }
}
export interface SentryHint {
  originalException?: unknown
  attachments?: unknown[]
  captureContext?: unknown
}

export interface DiagnosticAttachment {
  filename: string
  data: Uint8Array
  contentType: string
}

// Materialize uploaded input after an API failure, using SDK attachments.
export async function requestBodyDiagnostics(body: unknown): Promise<{
  body: unknown
  attachments: DiagnosticAttachment[]
}> {
  const attachments: DiagnosticAttachment[] = []
  async function value(input: unknown) {
    if (typeof Blob !== 'undefined' && input instanceof Blob) {
      const name = 'name' in input ? String(input.name) : 'request-body'
      const filename = `request-${attachments.length}-${name}`
      const attachment = {
        filename,
        data: new Uint8Array(await input.arrayBuffer()),
        contentType: input.type,
      }
      attachments.push(attachment)
      return { filename: name, content_type: input.type, bytes: input.size, attachment: filename }
    }
    return input
  }
  if (typeof FormData !== 'undefined' && body instanceof FormData) {
    const entries = []
    for (const [key, input] of body.entries()) entries.push([key, await value(input)])
    return { body: entries, attachments }
  }
  if (typeof URLSearchParams !== 'undefined' && body instanceof URLSearchParams) {
    return { body: Array.from(body.entries()), attachments }
  }
  return { body: await value(body), attachments }
}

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
      ...(typeof error.provider === 'string' ? { provider: error.provider } : {}),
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

export function diagnosticValue(value: unknown, seen = new WeakSet<object>()): unknown {
  if (value === null || typeof value !== 'object') {
    return typeof value === 'bigint' ? String(value) : value
  }
  if (value instanceof Date) return value.toISOString()
  if (seen.has(value)) return '[Circular]'
  seen.add(value)
  const result =
    value instanceof Map
      ? diagnosticValue(Array.from(value.entries()), seen)
      : value instanceof Set
        ? diagnosticValue(Array.from(value.values()), seen)
        : Array.isArray(value)
          ? value.map((entry) => diagnosticValue(entry, seen))
          : Object.fromEntries(
              Object.getOwnPropertyNames(value).map((key) => [
                key,
                diagnosticValue((value as RecordValue)[key], seen),
              ])
            )
  seen.delete(value)
  return result
}

export function enrichSentryEvent(event: RecordValue, hint: SentryHint = {}): RecordValue {
  // Restore per-capture data before SDK depth/breadth normalization loses it.
  event.contexts = {
    ...record(event.contexts),
    ...record(diagnosticValue(record(hint.captureContext).contexts)),
  }
  const exceptions: RecordValue[] = []
  const seen = new Set<unknown>()
  function visit(value: unknown, path: string) {
    if (value === undefined || value === null || seen.has(value)) return
    seen.add(value)
    if (typeof value !== 'object') {
      exceptions.push({ path, type: typeof value, message: String(value) })
      return
    }
    const error = record(value)
    if (error.cause !== undefined) visit(error.cause, `${path}.cause`)
    if (Array.isArray(error.errors)) {
      error.errors.forEach((child, index) => visit(child, `${path}.errors.${index}`))
    }
    const properties = Object.fromEntries(
      Object.getOwnPropertyNames(value)
        .filter((key) => key !== 'cause' && key !== 'errors')
        .map((key) => [key, error[key]])
    )
    exceptions.push({
      ...record(diagnosticValue(properties)),
      path,
      type: value instanceof Error ? value.name : value.constructor?.name,
      api_error: diagnosticValue(error.body),
      validation_issues: diagnosticValue(record(error.zodError).issues),
      ...diagnose(error),
    })
  }
  visit(hint.originalException, 'exception')
  const diagnosis = exceptions.find((entry) => entry.error_code)
  const tags = { ...record(event.tags) }
  if (diagnosis) {
    tags.cause_error_code = diagnosis.error_code
    tags.error_code ??= diagnosis.error_code
    for (const key of ['http_status', 'provider', 'model']) {
      if (diagnosis[key] !== undefined) tags[key] = diagnosis[key]
    }
  }
  for (const key of ['provider', 'model']) {
    const identity = exceptions.find((entry) => typeof entry[key] === 'string')
    if (identity) tags[key] = identity[key]
  }
  event.tags = tags
  if (exceptions.length) {
    event.contexts = {
      ...record(event.contexts),
      exception_details: { exceptions },
    }
  }
  if (event.type !== 'transaction') {
    const data = JSON.stringify(event.contexts)
    const bytes = new TextEncoder().encode(data).length
    if (bytes > 16384) {
      const filename = 'vestry-diagnostics.json'
      hint.attachments = [
        ...(hint.attachments ?? []),
        { filename, data, contentType: 'application/json' },
      ]
      const contexts = record(event.contexts)
      contexts.diagnostic_attachment = { filename, bytes }
      if (bytes > 512 * 1024) {
        for (const key of Object.keys(contexts)) {
          if (!['trace', 'run', 'diagnostic_attachment'].includes(key)) {
            contexts[key] = { attachment: filename }
          }
        }
      }
    }
  }
  return event
}
