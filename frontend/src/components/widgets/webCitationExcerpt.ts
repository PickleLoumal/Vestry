import type { AttributionGraphSnapshot, EvidenceItem } from '@vestry/runtime-contracts'

export function isWebPageBody(item: EvidenceItem): boolean {
  return item.source === 'web' && (item.locator === 'content' || item.locator.endsWith('.content'))
}

/** Display only located source quotes for this citation, never a fetched page body. */
export function webCitationExcerpt(
  attribution: Pick<AttributionGraphSnapshot, 'edges' | 'evidence_spans'>,
  edgeIds: readonly string[],
  items: readonly EvidenceItem[],
): string | null {
  const itemsById = new Map(items.map((item) => [item.evidence_id, item]))
  const spansById = new Map(attribution.evidence_spans.map((span) => [span.span_id, span]))
  const quotes = new Set<string>()
  for (const edge of attribution.edges) {
    if (!edgeIds.includes(edge.edge_id)) continue
    for (const binding of edge.bindings) {
      const item = itemsById.get(binding.evidence_id)
      if (!item) continue
      for (const id of binding.evidence_span_ids) {
        if (!item.source_span_ids.includes(id)) continue
        const span = spansById.get(id)
        if (span?.kind !== 'text') continue
        const quote = span.quote.trim()
        // A whole-page binding is not an excerpt. Keep it in the original graph.
        if (isWebPageBody(item) && quote === item.display_value.trim()) continue
        if (!quote || quote.length > 600) continue
        quotes.add(quote)
      }
    }
  }
  return quotes.size ? [...quotes].join('\n\n') : null
}
