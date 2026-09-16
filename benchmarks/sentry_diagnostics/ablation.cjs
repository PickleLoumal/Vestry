// Offline ablations only. No experiment switches are shipped in the application.
const { scrubSentryEvent: baseline } = require(process.argv[2])
const { scrubSentryEvent: current } = require(process.argv[3])
const canary = 'SENTRY_CANARY_ACCOUNT'
const frame = { filename: 'https://example.com/assets/index-B123.js', function: 'render', lineno: 4, colno: 8, vars: { account: canary } }
const http = Object.assign(new Error(`HTTP 403 ${canary}`), { status: 403 })
const wrapper = new Error(canary, { cause: http })
const event = {
  message: canary,
  request: { url: `http://127.0.0.1:8642/transactions/suggest-defaults?token=${canary}`, method: 'POST', data: canary },
  exception: { values: [
    { type: 'Error', value: http.message, mechanism: { type: 'chained', handled: true, parent_id: 0 }, stacktrace: { frames: [frame] } },
    { type: 'Error', value: canary, mechanism: { type: 'generic', handled: false }, stacktrace: { frames: [frame] } },
  ] },
  contexts: { trace: { trace_id: 'a'.repeat(32), span_id: 'b'.repeat(16), data: canary }, custom: { account: canary } },
  breadcrumbs: [{ category: 'fetch', data: { method: 'POST', status_code: 403, body: canary } }],
  extra: { body: canary },
}
const samples = [
  { event, hint: { originalException: wrapper } },
  { event: { exception: { values: [{ type: 'Error', value: canary }] } }, hint: { originalException: Object.assign(new Error(canary), { code: 'ENOSPC' }) } },
  { event: { exception: { values: [{ type: 'TypeError', value: `Cannot read properties of undefined (reading '${canary}')` }] } }, hint: {} },
  { event: { message: 'Renderer process exited', tags: { exit_code: 9, reason: 'crashed' } }, hint: {} },
  { event: { contexts: { os: { name: { body: canary } } }, tags: { error_code: { body: canary } } }, hint: {} },
]
function run(variant) {
  const results = samples.map(({ event: raw, hint }) => {
    const input = structuredClone(raw)
    const output = variant === 'baseline' ? baseline(input) : variant === 'no_filter' ? input : current(input, { ...hint })
    if (variant === 'raw_messages' && raw.exception) output.exception.values.forEach((v, i) => { v.value = raw.exception.values[i].value })
    if (variant === 'raw_breadcrumbs') output.breadcrumbs = raw.breadcrumbs
    if (variant === 'raw_contexts') output.contexts = raw.contexts
    if (variant === 'raw_stacks' && raw.exception) output.exception.values.forEach((v, i) => { v.stacktrace = raw.exception.values[i].stacktrace })
    return output
  })
  const first = results[0]
  const checks = {
    http_status: first.tags?.http_status === 403,
    cause_summary: first.exception?.values.at(-1).value.includes('403'),
    route: first.request?.url.endsWith('/transactions/suggest-defaults'),
    method: first.request?.method === 'POST',
    mechanism: first.exception?.values[0].mechanism?.parent_id === 0 && first.exception.values[1].mechanism?.handled === false,
    trace: first.contexts?.trace?.trace_id === 'a'.repeat(32),
    http_breadcrumb: first.breadcrumbs?.[0].data?.status_code === 403,
    source_map_url: first.exception?.values[0].stacktrace?.frames[0].filename === frame.filename,
    system_code: results[1].tags?.error_code === 'ENOSPC',
    js_runtime: results[2].tags?.error_code === 'null_property_access',
    desktop_exit: results[3].message === 'Renderer process exited',
  }
  return { variant, checks, recovered: Object.values(checks).filter(Boolean).length, total: Object.keys(checks).length, leaking_events: results.filter(r => JSON.stringify(r).includes(canary)).length, samples: results.length }
}
console.log(JSON.stringify(['baseline', 'no_filter', 'raw_messages', 'raw_breadcrumbs', 'raw_contexts', 'raw_stacks', 'current'].map(run)))
