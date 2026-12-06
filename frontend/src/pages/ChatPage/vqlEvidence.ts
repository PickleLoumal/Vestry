import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { createContext, useMemo } from 'react'
import type { ChatTranscriptStore } from './chatTranscriptStore'
import type { ChatMessage } from './types'

type Evidence = Record<string, MaterializedToolEvidence>
export type ReadVqlEvidence = (references: string[]) => Promise<Evidence>

export type VqlEvidenceSource = {
  read: ReadVqlEvidence | null
  owner: object | null
  version: number
  awaitingFrontier: boolean
}
export const VqlEvidenceReader = createContext<VqlEvidenceSource>({
  read: null,
  owner: null,
  version: 0,
  awaitingFrontier: false,
})

export class IncompleteVqlPage extends Error {
  readonly values: Evidence

  constructor(
    values: Evidence,
    cause: unknown
  ) {
    super('A result page batch could not be read', { cause })
    this.values = values
  }
}

export function useVqlEvidenceSource(
  resolve: ChatTranscriptStore['resolveEvidence'],
  sessionId: string,
  message?: ChatMessage
) {
  const runId = message?.evidenceFrontier?.runId
  const version = message?.evidenceFrontier?.version ?? 0
  const awaitingFrontier = message?.streamComplete === false
  const owner = useMemo(() => {
    if (!resolve || !runId) return null
    return (version: number, refs: string[]) => resolve(sessionId, runId, version, refs)
  }, [resolve, sessionId, runId])
  const read = useMemo(
    () => owner && readVqlPages((refs) => owner(version, refs)),
    [owner, version]
  )
  return useMemo(
    () => ({ read, owner, version, awaitingFrontier }),
    [read, owner, version, awaitingFrontier]
  )
}

/** One immutable, authorized frontier. Overlapping pages share in-flight cells. */
export function readVqlPages(resolve: ReadVqlEvidence): ReadVqlEvidence {
  const pending = new Map<string, Promise<Evidence>>()
  return async (references) => {
    const requested = [...new Set(references)]
    const fresh = requested.filter((ref) => !pending.has(ref))
    for (let start = 0; start < fresh.length; start += 128) {
      const batch = fresh.slice(start, start + 128)
      const request = resolve(batch).finally(() => {
        for (const ref of batch) pending.delete(ref)
      })
      for (const ref of batch) pending.set(ref, request)
    }
    const batches = new Set(requested.map((ref) => pending.get(ref)!))
    const responses = await Promise.allSettled(batches)
    const result: Evidence = {}
    for (const response of responses)
      if (response.status === 'fulfilled') Object.assign(result, response.value)
    const selected = Object.fromEntries(
      requested.filter((ref) => Object.hasOwn(result, ref)).map((ref) => [ref, result[ref]])
    )
    const failure = responses.find((response) => response.status === 'rejected')
    if (failure) throw new IncompleteVqlPage(selected, failure.reason)
    return selected
  }
}
