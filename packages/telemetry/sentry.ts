// One egress policy for Electron and the renderer. No SDK or application imports.
import routes from '../../vestry/desktop/sentry_routes.json'

type RecordValue = Record<string, unknown>
export interface SentryHint {
  originalException?: unknown
  attachments?: unknown[]
}
const routePatterns = [...routes]
  .sort(
    (a, b) =>
      (a.match(/\{/g)?.length ?? 0) - (b.match(/\{/g)?.length ?? 0) ||
      b.length - a.length,
  )
  .map(
    (route) =>
      [
        new RegExp(
          `^${route
            .split('/')
            .map((part) =>
              part.startsWith('{')
                ? '[^/]+'
                : part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'),
            )
            .join('/')}/?$`,
        ),
        route,
      ] as const,
  )
const methods = new Set([
  'GET',
  'POST',
  'PUT',
  'PATCH',
  'DELETE',
  'HEAD',
  'OPTIONS',
  'CONNECT',
  'TRACE',
])
const providers = new Set([
  'qwen',
  'deepseek',
  'glm',
  'gemini',
  'xai',
  'openai',
  'anthropic',
])
const contextFields: Record<string, string[]> = {
  app: ['app_build', 'app_identifier', 'app_name', 'app_version'],
  browser: ['name', 'version'],
  device: ['arch', 'brand', 'family', 'model'],
  electron: ['name', 'version'],
  os: ['build', 'kernel_version', 'name', 'version'],
  runtime: ['name', 'version'],
  trace: ['trace_id', 'span_id', 'parent_span_id', 'op', 'status'],
}
const tagKeys = [
  'app_version',
  'architecture',
  'beta_cohort',
  'build_sha',
  'error_code',
  'exit_code',
  'locale',
  'platform',
  'reason',
  'runtime_mode',
  'stage',
]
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
const staticMessages = new Set([
  'Renderer process exited',
  'Desktop update failed',
  'Desktop updater setup failed',
])

function record(value: unknown): RecordValue {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as RecordValue)
    : {}
}
function pick(value: unknown, keys: string[]): RecordValue {
  return Object.fromEntries(
    Object.entries(record(value)).filter(
      ([key, field]) =>
        keys.includes(key) &&
        ['string', 'number', 'boolean'].includes(typeof field),
    ),
  )
}
function identifier(value: unknown): string | undefined {
  return typeof value === 'string' && /^[a-zA-Z_][\w.:-]{0,119}$/.test(value)
    ? value
    : undefined
}
function status(value: unknown): number | undefined {
  return typeof value === 'number' &&
    Number.isInteger(value) &&
    value >= 100 &&
    value <= 599
    ? value
    : undefined
}
function route(path: string): string {
  return (
    routePatterns.find(([pattern]) => pattern.test(path))?.[1] ?? '/:unmatched'
  )
}
function scrubUrl(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined
  try {
    const url = new URL(value, 'http://localhost')
    if (!['http:', 'https:'].includes(url.protocol)) return undefined
    return `${url.origin}${route(url.pathname)}`
  } catch {
    return undefined
  }
}
function file(value: unknown): string | undefined {
  if (typeof value !== 'string' || !value) return undefined
  const normalized = value.replaceAll('\\', '/').split(/[?#]/)[0]
  // Preserve deployed asset URLs so uploaded source maps still resolve.
  if (/^https?:/.test(value)) {
    try {
      const url = new URL(value)
      if (/^\/(assets|src)\/[\w/.-]+\.(m?js|cjs|tsx?|jsx)$/.test(url.pathname))
        return `${url.origin}${url.pathname}`
    } catch {
      /* Fall back to a filename without a machine prefix. */
    }
  }
  if (/^node:[\w/.-]+$/.test(value)) return value
  const source = normalized.match(
    /(?:^|\/)((?:src|desktop\/dist)\/[\w/.-]+\.(?:m?js|cjs|tsx?|jsx))$/,
  )?.[1]
  return `app:///${source ?? normalized.split('/').at(-1)}`
}
function stacktrace(value: unknown): RecordValue | undefined {
  const frames = record(value).frames
  if (!Array.isArray(frames)) return undefined
  return {
    frames: frames.map((candidate) => {
      const frame = record(candidate)
      const safe = pick(frame, [
        'function',
        'module',
        'lineno',
        'colno',
        'in_app',
      ])
      const filename = file(frame.filename ?? frame.abs_path)
      if (filename) safe.filename = filename
      return safe
    }),
  }
}
function diagnose(value: unknown): RecordValue {
  const error = record(value)
  const httpStatus = status(
    error.status ?? error.statusCode ?? error.status_code,
  )
  if (httpStatus)
    return {
      error_code:
        httpCodes[httpStatus] ??
        (httpStatus >= 500 ? 'upstream_server_error' : 'http_error'),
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
  if (name === 'ValidationError' || name === 'ZodError')
    return { error_code: 'validation_error' }
  const message = error.message ?? error.value
  if (typeof message === 'string') {
    // Retain only the engine's fixed diagnosis, never the property/value suffix.
    if (/^Cannot (read|set) propert(?:y|ies) of (undefined|null)/.test(message))
      return { error_code: 'null_property_access' }
    if (
      /^(Failed to fetch|NetworkError when attempting to fetch resource\.?|Load failed)$/.test(
        message,
      )
    )
      return { error_code: 'network_error' }
    if (
      /^(Loading chunk \S+ failed|Failed to fetch dynamically imported module:)/.test(
        message,
      )
    )
      return { error_code: 'chunk_load_failed' }
    if (/^Maximum call stack size exceeded$/.test(message))
      return { error_code: 'stack_overflow' }
  }
  return {}
}
function summary(diagnostic: RecordValue): string {
  if (diagnostic.http_status)
    return `${diagnostic.provider ? `${diagnostic.provider} ` : ''}HTTP ${diagnostic.http_status} (${diagnostic.error_code})`
  return (
    (
      {
        operation_aborted: 'Operation aborted',
        timeout: 'Operation timed out',
        validation_error: 'Schema validation failed',
        network_error: 'Network transport failed',
        null_property_access: 'Cannot access a property of null or undefined',
        chunk_load_failed: 'JavaScript chunk load failed',
        stack_overflow: 'Maximum call stack size exceeded',
      } as Record<string, string>
    )[String(diagnostic.error_code)] ??
    `System error (${diagnostic.error_code})`
  )
}

export function scrubSentryEvent(
  event: RecordValue,
  hint: SentryHint = {},
): RecordValue {
  hint.attachments = []
  const user = record(event.user)
  event.user = typeof user.id === 'string' ? { id: user.id } : undefined
  const request = record(event.request)
  const url = scrubUrl(request.url)
  event.request = url
    ? {
        url,
        ...(methods.has(String(request.method))
          ? { method: request.method }
          : {}),
      }
    : undefined
  const crumbs = Array.isArray(event.breadcrumbs)
    ? event.breadcrumbs
    : record(event.breadcrumbs).values
  event.breadcrumbs = Array.isArray(crumbs)
    ? crumbs.map((candidate) => {
        const crumb = record(candidate)
        const safe = pick(crumb, ['category', 'level', 'timestamp', 'type'])
        const data = record(crumb.data)
        const safeData: RecordValue = {}
        const httpStatus = status(data.status_code)
        if (httpStatus) safeData.status_code = httpStatus
        if (methods.has(String(data.method))) safeData.method = data.method
        if (Object.keys(safeData).length) safe.data = safeData
        return safe
      })
    : undefined
  const contexts = record(event.contexts)
  event.contexts = Object.fromEntries(
    Object.entries(contextFields).flatMap(([name, fields]) => {
      const safe = pick(contexts[name], fields)
      return Object.keys(safe).length ? [[name, safe]] : []
    }),
  )
  const tags = pick(event.tags, tagKeys)
  delete event.fingerprint
  const chain: unknown[] = []
  let cause = hint.originalException
  while (cause && !chain.includes(cause) && chain.length < 32) {
    chain.unshift(cause)
    cause = record(cause).cause
  }
  const diagnoses = chain.map(diagnose)
  let diagnostic = diagnoses.find((item) => item.error_code)
  const values = record(event.exception).values
  if (Array.isArray(values)) {
    event.exception = {
      values: values.map((candidate, index) => {
        const entry = record(candidate)
        const type = identifier(entry.type) ?? 'Error'
        const stack = stacktrace(entry.stacktrace)
        const own =
          chain.length === values.length &&
          (record(chain[index]).name ?? 'Error') === type
            ? diagnoses[index]
            : diagnose(entry)
        if (!diagnostic && own.error_code) diagnostic = own
        const location = (stack?.frames as RecordValue[] | undefined)
          ?.slice()
          .reverse()
          .find((frame) => identifier(frame.function))?.function
        const text = own.error_code
          ? summary(own)
          : diagnostic && index === values.length - 1
            ? `Caused by ${summary(diagnostic)}`
            : location
              ? `${type} in ${location}`
              : `${type} (details redacted)`
        const mechanism = pick(entry.mechanism, [
          'type',
          'handled',
          'exception_id',
          'parent_id',
          'is_exception_group',
        ])
        return {
          type,
          value: text,
          ...(identifier(entry.module) ? { module: entry.module } : {}),
          ...(Object.keys(mechanism).length ? { mechanism } : {}),
          ...(stack ? { stacktrace: stack } : {}),
        }
      }),
    }
  }
  if (diagnostic) {
    Object.assign(tags, diagnostic)
    event.fingerprint = [
      '{{ default }}',
      diagnostic.provider ?? 'application',
      diagnostic.error_code,
      String(diagnostic.http_status ?? ''),
    ]
  }
  event.tags = tags
  if (event.message)
    event.message = diagnostic
      ? summary(diagnostic)
      : staticMessages.has(String(event.message))
        ? event.message
        : 'Application error'
  if (
    record(event.transaction_info).source !== 'route' ||
    !routes.includes(String(event.transaction))
  ) {
    delete event.transaction
    delete event.transaction_info
  }
  const threads = record(event.threads).values
  const safeThreads = Array.isArray(threads)
    ? threads.flatMap((candidate) => {
        const thread = record(candidate)
        const stack = stacktrace(thread.stacktrace)
        return stack
          ? [
              {
                ...pick(thread, ['id', 'crashed', 'current']),
                stacktrace: stack,
              },
            ]
          : []
      })
    : []
  if (safeThreads.length) event.threads = { values: safeThreads }
  else delete event.threads
  if (event.stacktrace) event.stacktrace = stacktrace(event.stacktrace)
  const images = record(event.debug_meta).images
  const safeImages = Array.isArray(images)
    ? images.flatMap((candidate) => {
        const image = record(candidate)
        const codeFile = file(image.code_file)
        return image.type === 'sourcemap' &&
          typeof image.debug_id === 'string' &&
          /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(
            image.debug_id,
          ) &&
          codeFile
          ? [
              {
                type: 'sourcemap',
                debug_id: image.debug_id,
                code_file: codeFile,
              },
            ]
          : []
      })
    : []
  if (safeImages.length) event.debug_meta = { images: safeImages }
  else delete event.debug_meta
  for (const key of ['extra', 'logentry', 'modules', 'server_name'])
    delete event[key]
  if (!identifier(event.logger)) delete event.logger
  return event
}
