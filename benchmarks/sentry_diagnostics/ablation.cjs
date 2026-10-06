// Test-time TypeScript transpilation only; no application build or network transport.
const { execFileSync } = require('node:child_process')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const { transformSync } = require('../../frontend/node_modules/esbuild')
const root = path.resolve(__dirname, '../..')
const ref = process.argv[2]
const sourcePath = 'packages/telemetry/sentry.ts'
function load(source) {
  source = source.replace(/import routes from [^\n]+/, `const routes = ${execFileSync('git', ['show', `${ref}:vestry/desktop/sentry_routes.json`], { cwd: root, encoding: 'utf8' })}`)
  const module = { exports: {} }
  new Function('module', 'exports', transformSync(source, { loader: 'ts', format: 'cjs' }).code)(module, module.exports)
  return module.exports.enrichSentryEvent ?? module.exports.scrubSentryEvent
}
const baseline = load(execFileSync('git', ['show', `${ref}:${sourcePath}`], { cwd: root, encoding: 'utf8' }))
const current = load(readFileSync(path.join(root, sourcePath), 'utf8'))
const fixture = JSON.parse(readFileSync(path.join(__dirname, 'detail_fixture.json'), 'utf8'))
function score(event) {
  const text = JSON.stringify(event)
  return Object.fromEntries(Object.entries(fixture.diagnostics).map(([key, value]) => [key, text.includes(value)]))
}
const results = ['baseline', 'restore_message', 'restore_user', 'restore_breadcrumbs', 'restore_contexts', 'restore_extra', 'no_filter', 'current'].map(variant => {
  let event = structuredClone(fixture.event)
  const original = structuredClone(event)
  if (variant !== 'no_filter') event = (variant === 'current' ? current : baseline)(event, {})
  const field = {restore_message:'exception', restore_user:'user',restore_breadcrumbs:'breadcrumbs',restore_contexts:'contexts',restore_extra:'extra'}[variant]
  if (field) event[field] = original[field]
  const checks = score(event)
  const serialized = JSON.stringify(event)
  return { variant, checks, retained: Object.values(checks).filter(Boolean).length, total: Object.keys(checks).length, leaked_credentials: fixture.credentials.filter(value => serialized.includes(value)), bulk_payload: serialized.includes('BULK_CONTENT_CANARY') }
})
process.stdout.write(JSON.stringify(results))
