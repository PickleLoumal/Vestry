import type { AttributionGraphSnapshot } from '@vestry/runtime-contracts'

/** Match the backend verifier's definition of numeric evidence presented to users. */
export const postHocVerifiableNumericEvidenceIds = (
  attribution: Pick<AttributionGraphSnapshot, 'evidence' | 'edges' | 'citation_groups'>
): Set<string> => {
  const evidenceById = new Map(
    attribution.evidence.map((evidence) => [evidence.evidence_id, evidence])
  )
  const edgeById = new Map(attribution.edges.map((edge) => [edge.edge_id, edge]))
  const evidenceIds = new Set<string>()

  for (const edge of attribution.edges) {
    for (const binding of edge.bindings) {
      const evidence = evidenceById.get(binding.evidence_id)
      if (evidence?.quantity != null && binding.value_mention_ids.length > 0) {
        evidenceIds.add(evidence.evidence_id)
      }
    }
  }

  for (const group of attribution.citation_groups) {
    for (const edgeId of group.edge_ids) {
      const edge = edgeById.get(edgeId)
      if (!edge) continue
      for (const binding of edge.bindings) {
        const evidence = evidenceById.get(binding.evidence_id)
        if (evidence?.quantity != null) evidenceIds.add(evidence.evidence_id)
      }
    }
  }

  return evidenceIds
}

export const hasPostHocVerifiableNumericEvidence = (
  attribution: AttributionGraphSnapshot | null | undefined
): boolean => attribution != null && postHocVerifiableNumericEvidenceIds(attribution).size > 0
