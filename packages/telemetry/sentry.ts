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

export function annotateFailure(
  error: unknown,
  operation: string,
  identity: RecordValue,
  inputs: RecordValue
): void {
  if (!(error instanceof Error)) return
  if (!('vestryFailure' in error)) {
    Object.assign(error, { vestryFailure: { operation, identity, inputs } })
  } else {
    const existing = record(record(error.vestryFailure).identity)
    for (const [key, value] of Object.entries(identity)) {
      if (value !== undefined && value !== null) existing[key] = value
    }
  }
}

// Materialize uploaded input after an API failure, using SDK attachments.
export async function requestBodyDiagnostics(body: unknown): Promise<{
  body: unknown
  attachments: DiagnosticAttachment[]
}> {
  const attachments: DiagnosticAttachment[] = []
  let remainingBytes = DIAGNOSTIC_MAX_BYTES
  async function value(input: unknown) {
    if (typeof Blob !== 'undefined' && input instanceof Blob) {
      const name = 'name' in input ? String(input.name) : 'request-body'
      const filename = `request-${attachments.length}-${name}`
      if (input.size > remainingBytes) {
        return { filename: name, content_type: input.type, bytes: input.size, diagnostic_truncated: true }
      }
      remainingBytes -= input.size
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
    for (const [key, input] of body.entries()) {
      if (entries.length >= DIAGNOSTIC_MAX_ENTRIES) { entries.push(['diagnostic_truncated', true]); break }
      entries.push([key, await value(input)])
    }
    return { body: diagnosticValue(entries), attachments }
  }
  if (typeof URLSearchParams !== 'undefined' && body instanceof URLSearchParams) {
    const entries = []
    for (const entry of body.entries()) {
      if (entries.length >= DIAGNOSTIC_MAX_ENTRIES) { entries.push(['diagnostic_truncated', 'true']); break }
      entries.push(entry)
    }
    return { body: diagnosticValue(entries), attachments }
  }
  return { body: diagnosticValue(await value(body)), attachments }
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
declare const __VESTRY_API_ROUTES__: string[]
const routes = new Set(typeof __VESTRY_API_ROUTES__ === 'undefined' ? [] : __VESTRY_API_ROUTES__)
const parameterized = [...routes].filter(route => route.includes('{')).map(route => {
  const template = route.replace(/\{([^}]+)\}/g, ':$1')
  return { template, segments: template.split('/') }
})

export function diagnosticApiRoute(url: string): string {
  const path = url.split(/[?#]/, 1)[0].replace(/^https?:\/\/[^/]+/i, '').replace(/\/+$/, '') || '/'
  if (routes.has(path)) return path
  const segments = path.split('/')
  for (const route of parameterized) {
    if (route.segments.length === segments.length && route.segments.every((part, i) =>
      part === segments[i] || (part.startsWith(':') && Boolean(segments[i])))) return route.template
  }
  return '/unknown'
}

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

// Budgets apply before serialization/encoding, including shared subgraphs.
export const DIAGNOSTIC_MAX_BYTES = 256 * 1024
const DIAGNOSTIC_MAX_NODES = 2048
const DIAGNOSTIC_MAX_CHARS = 64 * 1024
const DIAGNOSTIC_MAX_STRING = 16 * 1024
const DIAGNOSTIC_MAX_ENTRIES = 128
const TRUNCATED = '[Diagnostic truncated]'
const CREDENTIAL_FIELDS = new Set([
  'authorization', 'proxyauthorization', 'cookie', 'setcookie',
  'apikey', 'accesstoken', 'refreshtoken', 'password', 'clientsecret',
])
const isCredentialField = (key: string) => CREDENTIAL_FIELDS.has(key.toLowerCase().replace(/[-_]/g, ''))

export function diagnosticValue(value: unknown, seen = new WeakSet<object>()): unknown {
  let nodes = DIAGNOSTIC_MAX_NODES
  let chars = DIAGNOSTIC_MAX_CHARS
  const text = (value: string) => {
    const limit = Math.min(chars, DIAGNOSTIC_MAX_STRING)
    const result = value.slice(0, limit)
    chars -= result.length
    return result.length === value.length ? result : result + TRUNCATED
  }
  const visit = (value: unknown, depth: number): unknown => {
    if (--nodes < 0 || depth > 16 || chars <= 0) return TRUNCATED
    if (typeof value === 'string') return text(value)
    if (typeof value === 'bigint') return text(String(value))
    if (value === null || typeof value !== 'object') return value
    if (seen.has(value)) return '[Circular]'
    seen.add(value)
    try {
      if (value instanceof Date) return Number.isNaN(value.getTime()) ? '[Invalid Date]' : value.toISOString()
      // Headers and form fields can also arrive as [name, value] entries.
      if (Array.isArray(value) && value.length === 2 && typeof value[0] === 'string' && isCredentialField(value[0])) {
        return [value[0], '[Filtered]']
      }
      if (Array.isArray(value) || value instanceof Map || value instanceof Set) {
        const result: unknown[] = []
        const values = value instanceof Map ? value.entries() : value.values()
        for (const entry of values) {
          if (result.length >= DIAGNOSTIC_MAX_ENTRIES || nodes <= 0 || chars <= 0) {
            result.push(TRUNCATED)
            break
          }
          result.push(visit(entry, depth + 1))
        }
        return result
      }
      const result: RecordValue = {}
      let count = 0
      const copy = (key: string) => {
        const descriptor = Object.getOwnPropertyDescriptor(value, key)
        if (!descriptor) return
        const name = text(key)
        Object.defineProperty(result, name, { enumerable: true, configurable: true, writable: true,
          value: isCredentialField(key) ? '[Filtered]' : 'value' in descriptor ? visit(descriptor.value, depth + 1) : '[Accessor]' })
        count += 1
      }
      // Error identity/cause survives even if its payload consumes the budget.
      if (value instanceof Error) {
        for (const key of ['name', 'message', 'stack', 'status', 'code', 'provider', 'model', 'cause', 'errors']) copy(key)
        result.name ??= value instanceof AggregateError ? 'AggregateError' : 'Error'
      }
      for (const key in value) {
        if (!Object.prototype.hasOwnProperty.call(value, key) || Object.prototype.hasOwnProperty.call(result, key)) continue
        if (count >= DIAGNOSTIC_MAX_ENTRIES || nodes <= 0 || chars <= 0) {
          result.__diagnostic_truncated__ = true
          break
        }
        copy(key)
      }
      return result
    } catch {
      // A hostile accessor/proxy must not cause another global reporting error.
      return '[Diagnostic unreadable]'
    } finally {
      seen.delete(value)
    }
  }
  return visit(value, 0)
}

export function enrichSentryEvent(event: RecordValue, hint: SentryHint = {}): RecordValue {
  try {
    return enrichBoundedSentryEvent(event, hint)
  } catch {
    event.contexts = { diagnostic_failure: { reason: 'diagnostic_enrichment_failed' } }
    return event
  }
}

function enrichBoundedSentryEvent(event: RecordValue, hint: SentryHint = {}): RecordValue {
  const failure = record(record(hint.originalException).vestryFailure)
  for (const key of ['request', 'extra', 'breadcrumbs']) {
    if (event[key] !== undefined) event[key] = diagnosticValue(event[key])
  }
  // Restore per-capture data before SDK depth/breadth normalization loses it.
  event.contexts = {
    ...record(diagnosticValue(event.contexts)),
    ...record(diagnosticValue(record(hint.captureContext).contexts)),
  }
  const exceptions: RecordValue[] = []
  const seen = new Set<unknown>()
  function visit(value: unknown, path: string) {
    if (value === undefined || value === null || seen.has(value) || seen.size >= 32) return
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
        .filter((key) => key !== 'cause' && key !== 'errors' && key !== 'vestryFailure')
        .map((key) => [key, error[key]])
    )
    exceptions.push({
      ...record(diagnosticValue(properties)),
      path,
      type: typeof error.name === 'string' ? error.name : value.constructor?.name,
      api_error: diagnosticValue(error.body),
      validation_issues: diagnosticValue(record(error.zodError).issues),
      ...diagnose(error),
    })
  }
  visit(diagnosticValue(hint.originalException), 'exception')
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
  event.contexts = diagnosticValue(event.contexts)
  if (event.type !== 'transaction') {
    let data = JSON.stringify(event.contexts)
    let bytes = new TextEncoder().encode(data).length
    if (bytes > DIAGNOSTIC_MAX_BYTES) {
      // Encoding is already bounded by node/character limits; never attach an
      // oversized diagnostic just because it was removed from event.contexts.
      event.contexts = { diagnostic_truncation: { reason: 'byte_budget', bytes } }
      data = JSON.stringify(event.contexts)
      bytes = data.length
    }
    if (bytes > 16384) {
      const filename = 'vestry-diagnostics.json'
      hint.attachments = [
        ...(hint.attachments ?? []),
        { filename, data, contentType: 'application/json' },
      ]
      const contexts = record(event.contexts)
      contexts.diagnostic_attachment = { filename, bytes }
      for (const key of Object.keys(contexts)) {
        if (!['trace', 'run', 'diagnostic_attachment'].includes(key)) {
          contexts[key] = { attachment: filename }
        }
      }
    }
  }
  if (failure.operation) {
    const exception = record(hint.originalException)
    const identity = { ...record(failure.identity) }
    identity.user_id ??= record(event.user).id
    for (const key of ['request_id', 'session_id', 'run_id']) identity[key] ??= record(event.tags)[key]
    let redacted = false
    // Reproduction inputs are JSON owned by the wire/store boundary. Keep
    // their full content in an attachment, outside SDK context truncation.
    const content = JSON.stringify({
      version: 1, ...failure, identity, release: event.release,
      build_sha: record(event.tags).build_sha,
      expected_exception: { type: exception.name, message: exception.message },
    }, (key, value) => {
      if (isCredentialField(key)) { redacted = true; return '[Filtered]' }
      if (Array.isArray(value) && value.length === 2 && typeof value[0] === 'string' && isCredentialField(value[0])) {
        redacted = true
        return [value[0], '[Filtered]']
      }
      return value
    })
    const data = JSON.stringify({ ...JSON.parse(content), credentials_redacted: redacted })
    const filename = 'vestry-reproduction.json'
    hint.attachments = [...(hint.attachments ?? []), {
      filename, data: new TextEncoder().encode(data), contentType: 'application/json',
    }]
    event.contexts = { ...record(event.contexts), failure: {
      operation: failure.operation, ...diagnosticValue(identity) as RecordValue,
      reproduction: { filename, bytes: new TextEncoder().encode(data).length, credentials_redacted: redacted },
    } }
    event.tags = { ...record(event.tags), failure_operation: failure.operation }
    for (const [key, value] of Object.entries(identity)) {
      if (typeof value === 'string' || typeof value === 'number') record(event.tags)[key] ??= String(value)
    }
  }
  return event
}
