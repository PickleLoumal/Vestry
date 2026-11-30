import type { Envelope, Metric, SerializedMetricContainer } from '@sentry/core/browser'

export const productMetricDimensions = new Set([
  'app_version', 'architecture', 'beta_cohort', 'build_sha', 'duration_bucket',
  'error_code', 'feature_area', 'locale', 'platform', 'result', 'runtime_mode',
])

const sdkDimensions = new Set([
  'event_name', 'sentry.environment', 'sentry.release', 'sentry.sdk.name', 'sentry.sdk.version',
])
const dimensionsKey = 'vestry.metric_dimensions'
const sequenceKey = 'sentry.timestamp.sequence'
const allowed = (key: string) => productMetricDimensions.has(key) || sdkDimensions.has(key)

// This hook runs after user enrichment but before scope attributes are merged.
// Preserve which dimensions actually belonged to the metric, including absent optional dimensions.
export function prepareRendererMetric(metric: Metric): Metric | null {
  if (metric.name !== 'vestry.product.event' || metric.type !== 'counter') return null
  const attributes = Object.fromEntries(Object.entries(metric.attributes ?? {}).filter(([key]) => allowed(key)))
  return { ...metric, attributes: { ...attributes, [dimensionsKey]: Object.keys(attributes) } }
}

export function sanitizeRendererMetrics(envelope: Envelope): void {
  for (let index = envelope[1].length - 1; index >= 0; index--) {
    const [header, body] = envelope[1][index]
    if (header.type !== 'trace_metric') continue
    const container = body as SerializedMetricContainer
    container.items = (container.items ?? []).filter(metric => {
      const attributes = metric.attributes ?? {}
      const source: unknown = attributes[dimensionsKey]?.value
      if (metric.name !== 'vestry.product.event' || metric.type !== 'counter' || !Array.isArray(source)) return false
      for (const key of Object.keys(attributes)) {
        if (key === sequenceKey || (allowed(key) && source.includes(key))) continue
        delete attributes[key]
      }
      // The SDK adds the active diagnostic trace after beforeSendMetric.
      metric.trace_id = crypto.randomUUID().replaceAll('-', '')
      delete metric.span_id
      return true
    })
    if (container.items.length) header.item_count = container.items.length
    else envelope[1].splice(index, 1)
  }
}
