// Shared technical metadata for renderer and Electron error reports.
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

export function annotateFailure(
  error: unknown,
  operation: string,
  identity: RecordValue
): void {
  if (!(error instanceof Error)) return
  if (!('vestryFailure' in error)) {
    Object.assign(error, { vestryFailure: { operation, identity } })
  } else {
    const existing = record(record(error.vestryFailure).identity)
    for (const [key, value] of Object.entries(identity)) {
      if (value !== undefined && value !== null) existing[key] = value
    }
  }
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
    // Classify known failures before discarding their free-form text.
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

declare const __VESTRY_API_ROUTES__: string[]
const routes = new Set(typeof __VESTRY_API_ROUTES__ === 'undefined' ? [] : __VESTRY_API_ROUTES__)
const parameterized = [...routes].filter(route => route.includes('{')).map(route => {
  const template = route.replace(/\{([^}]+)\}/g, ':$1')
  return { template, segments: template.split('/') }
})

const routeTemplates = new Set([...routes, ...parameterized.map(route => route.template), '/updates/ws', '/unknown'])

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

// Only fields whose producers describe an operation may cross the reporting boundary.
const technicalKeys = new Set([
  'operation', 'stage', 'state', 'previous_state', 'backend_state', 'method',
  'request_id', 'session_id', 'run_id', 'call_id', 'job_id', 'user_id',
  'schema_version', 'seq', 'failed_seq', 'last_seq', 'record_seq', 'record_kind',
  'error_code', 'cause_error_code', 'failure_operation', 'failure_signature',
  'http_status', 'close_code', 'failure_type', 'duration_ms', 'attempt', 'retry_count',
  'renderer_online', 'renderer_visibility', 'tool_name', 'provider', 'model', 'result',
  'app_version', 'build_sha', 'business_source_sha', 'platform', 'architecture',
  'beta_cohort', 'runtime_mode', 'feature_area', 'trace_id', 'span_id', 'parent_span_id',
  'api_route', 'op', 'status', 'event', 'runtime', 'mechanism', 'code', 'errno', 'syscall',
])

export function technicalFields(value: unknown): RecordValue {
  const result: RecordValue = {}
  for (const key of technicalKeys) {
    const descriptor = Object.getOwnPropertyDescriptor(record(value), key)
    const item = descriptor?.value
    if (key === 'api_route' && !routeTemplates.has(item)) continue
    if (typeof item === 'boolean' || (typeof item === 'number' && Number.isFinite(item)) ||
        (typeof item === 'string' && /^[a-zA-Z0-9_./:@-]{1,160}$/.test(item))) result[key] = item
  }
  return result
}

function pick(value: unknown, keys: string[]): RecordValue {
  const input = record(value)
  return Object.fromEntries(keys.filter(key => input[key] !== undefined).map(key => [key, input[key]]))
}

// Preserve source-map lookup for application code while excluding document URLs,
// query strings, user info and data/blob URLs from stack or debug metadata.
function codeLocation(value: unknown): string | undefined {
  if (typeof value !== 'string' || value.length > 4096 || /^(?:blob|data):/i.test(value)) return
  const path = value.split(/[?#]/, 1)[0]
  if (path.startsWith('node:')) return path
  if (!/\.(?:[cm]?[jt]sx?|wasm|node)$/i.test(path)) return
  const local = path.replaceAll('\\', '/')
  if (/^(?:file:|[a-z]:\/|\/(?:Users|home|private|tmp|var|Volumes)\/)/i.test(local)) {
    // Bundled source maps use the package path. Local parent directories can
    // include an account name or a downloaded document's name.
    const packaged = /\/(?:app\.asar|app\.asar\.unpacked)\/(.+)$/.exec(local)
    return 'app:///' + (packaged?.[1] ?? local.split('/').at(-1))
  }
  if (/^https?:\/\//i.test(path)) {
    try {
      const url = new URL(path)
      url.username = ''
      url.password = ''
      return url.href
    } catch { return }
  }
  return path
}

function stacktrace(value: unknown) {
  const frames = record(value).frames
  if (!Array.isArray(frames)) return undefined
  return { frames: frames.map(frame => {
    const result = pick(frame, ['function', 'module', 'lineno', 'colno', 'in_app'])
    for (const key of ['filename', 'abs_path']) {
      const path = codeLocation(frame[key])
      if (path) result[key] = path
    }
    return result
  }) }
}

const prepared = new WeakSet<object>()

export function enrichSentryEvent(event: RecordValue, hint: SentryHint = {}): RecordValue {
  hint.attachments = []
  const original = record(hint.originalException)
  const failure = record(original.vestryFailure)
  const diagnosis = diagnose(original)
  const contexts = record(event.contexts)
  const tags = technicalFields({ ...record(event.tags), ...record(failure.identity) })
  Object.assign(tags, technicalFields({ failure_operation: failure.operation }))
  if (diagnosis.error_code) {
    tags.error_code ??= diagnosis.error_code
    tags.cause_error_code = diagnosis.error_code
    Object.assign(tags, technicalFields(pick(diagnosis, ['provider', 'http_status'])))
  }
  const clean = pick(event, ['event_id', 'timestamp', 'platform', 'level', 'environment',
    'release', 'dist', 'sdk'])
  const images = record(event.debug_meta).images
  if (Array.isArray(images)) {
    clean.debug_meta = { images: images.filter(image => image.type === 'sourcemap' && codeLocation(image.code_file))
      .map(image => ({ type: 'sourcemap', code_file: codeLocation(image.code_file), debug_id: image.debug_id })) }
  }
  clean.tags = tags
  clean.user = pick(event.user, ['id', 'username', 'name'])
  clean.contexts = Object.fromEntries(['operation', 'backend', 'updater', 'trace', 'run', 'failure'].filter(key =>
    contexts[key]).map(key => [key, technicalFields(contexts[key])]))
  // Different API operations throw from the same fetcher. Keep Sentry's stack
  // grouping and add the stable request semantics, shared across releases.
  const operation = record(record(clean.contexts).operation)
  if (tags.error_code === 'api_request_failed' && operation.api_route) {
    clean.fingerprint = ['{{ default }}', operation.api_route, operation.method,
      operation.stage, operation.http_status].filter(value => value !== undefined).map(String)
  }
  if (failure.operation) record(clean.contexts).failure = technicalFields({
    operation: failure.operation, ...record(failure.identity),
  })
  const issues = Object.getOwnPropertyDescriptor(original, 'issues')?.value ?? record(original.zodError).issues
  if (Array.isArray(issues)) {
    const codes = issues.slice(0, 32).map(issue => record(issue).code)
      .filter((code): code is string => typeof code === 'string' && /^[a-z_]{1,40}$/.test(code))
    if (codes.length) record(clean.contexts).validation = { codes: [...new Set(codes)], count: issues.length }
  }
  // Exception messages, console breadcrumbs and SDK extras can contain entire
  // server responses. The SDK's exception types, causal links and code coordinates remain.
  const errors = record(event.exception).values
  if (Array.isArray(errors) && errors.length) {
    clean.exception = { values: errors.map(error => ({
      ...pick(error, ['type', 'module', 'thread_id']),
      value: tags.cause_error_code ?? tags.error_code ?? error.type ?? 'Application error',
      mechanism: pick(error.mechanism, ['type', 'handled', 'exception_id', 'parent_id', 'is_exception_group']),
      stacktrace: stacktrace(error.stacktrace),
    })) }
  } else {
    clean.message = tags.error_code ?? 'Application error'
  }
  if (Array.isArray(event.breadcrumbs)) clean.breadcrumbs = event.breadcrumbs
    .filter(crumb => crumb.category === 'vestry' && /^[a-z][a-z0-9_.]{0,79}$/.test(crumb.message))
    .map(crumb => ({ ...pick(crumb, ['category', 'message', 'timestamp', 'level']), data: technicalFields(crumb.data) }))
  prepared.add(clean)
  return clean
}

// Direct SDK sendEnvelope calls bypass beforeSend. Apply the same policy to
// these, without reprocessing an event already prepared by the SDK hook.
export function prepareAutomaticItems(items: Array<[{ type: string }, unknown]>): void {
  for (let index = items.length - 1; index >= 0; index--) {
    const [header, body] = items[index]
    if (header.type === 'attachment') items.splice(index, 1)
    else if (header.type === 'event' && !prepared.has(body as object)) {
      try { items[index][1] = enrichSentryEvent(record(body)) }
      catch { items.splice(index, 1) }
    }
  }
}
