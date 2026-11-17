import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'

type ResultManifest = {
  presentation_id: string
  rows: Array<{ cells: Record<string, string> }>
  evidence_bindings?: Record<string, string>
}

/** Resolve native result coordinates without rewriting the streamed prose. */
export const createLiveEvidenceIndex = (
  evidence: readonly MaterializedToolEvidence[]
): ReadonlyMap<string, MaterializedToolEvidence> => {
  const byId = new Map(evidence.map((entry) => [entry.item.evidence_id, entry]))
  const byLocator = new Map(
    evidence.map((entry) => [
      `${entry.item.origin_run_id}/${entry.item.origin_call_id}/${entry.item.locator}`,
      entry,
    ])
  )
  const index = new (class extends Map<string, MaterializedToolEvidence> {
    get(reference: string): MaterializedToolEvidence | undefined {
      const entry = super.get(reference)
      if (entry) return entry
      const match =
        /^(vql:\/\/results\/[a-f0-9]{32})#\/(row_count|rows\/(0|[1-9][0-9]*)\/(.+))$/.exec(
          reference
        )
      if (!match) return undefined
      const root = super.get(match[1])
      const manifest = root?.item.metadata.vql_result as unknown as ResultManifest | undefined
      if (!root || !manifest) return undefined
      if (match[2] === 'row_count') return root
      let field: string
      try {
        field = decodeURIComponent(match[4]).replace(/~1/g, '/').replace(/~0/g, '~')
      } catch {
        return undefined
      }
      const locator = manifest.rows[Number(match[3])]?.cells[field]
      if (locator === undefined) return undefined
      const id = manifest.evidence_bindings?.[locator]
      return id
        ? byId.get(id)
        : byLocator.get(`${root.item.origin_run_id}/${root.item.origin_call_id}/${locator}`)
    }
  })()
  for (const entry of evidence) {
    for (const reference of entry.references ?? []) index.set(reference, entry)
    index.set(entry.model_ref, entry)
    index.set(entry.handle.alias, entry)
    const manifest = entry.item.metadata.vql_result as unknown as ResultManifest | undefined
    if (manifest) {
      const ref = `vql://results/${manifest.presentation_id}`
      index.set(ref, entry)
    }
  }
  return index
}

export const resolveLiveEvidenceReferences = (
  references: string,
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>
): MaterializedToolEvidence[] =>
  references.split(',').flatMap((reference) => {
    const evidence = evidenceByReference.get(reference.trim())
    return evidence ? [evidence] : []
  })
