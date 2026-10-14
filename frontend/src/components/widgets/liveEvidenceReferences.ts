import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'

/** Model drafts use vN; the public preview lexer emits the stable handle alias. */
export const createLiveEvidenceIndex = (
  evidence: readonly MaterializedToolEvidence[]
): ReadonlyMap<string, MaterializedToolEvidence> => {
  const index = new Map<string, MaterializedToolEvidence>()
  for (const entry of evidence) {
    index.set(entry.model_ref, entry)
    index.set(entry.handle.alias, entry)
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
