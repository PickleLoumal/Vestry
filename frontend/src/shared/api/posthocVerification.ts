export type PostHocVerificationStatus = 'passed' | 'failed' | 'unverifiable' | 'not_applicable'

export interface PostHocVerificationCheck {
  code: string
  status: PostHocVerificationStatus
  message: string
}

export interface PostHocEvidenceVerification {
  evidenceId: string
  claimIds: string[]
  generatedConfidence: number | null
  verifiedConfidence: 0 | 1 | null
  status: 'passed' | 'failed' | 'unverifiable'
  reasonCodes: string[]
  checks: PostHocVerificationCheck[]
}

export interface PostHocCitationVerification {
  citationGroupId: string
  evidenceIds: string[]
  generatedConfidence: number | null
  verifiedConfidence: number | null
  status: PostHocVerificationStatus
  reasonCodes: string[]
}

export interface PostHocVerificationResult {
  schemaVersion: 2
  verificationId: string
  interactionId: string
  graphId: string
  graphHash: string
  projectionGraphHash?: string | null
  runId: string
  sessionId: string
  documentId: string
  documentRevision: number
  algorithmVersion: string
  inputDigest: string
  status: PostHocVerificationStatus
  generatedConfidence: number | null
  verifiedConfidence: number | null
  checkedCitationCount: number
  checkedNumericEvidenceCount: number
  citations: PostHocCitationVerification[]
  evidence: PostHocEvidenceVerification[]
}

export interface PostHocVerificationRecord {
  result: PostHocVerificationResult
  verifiedAt: string
}

const snakeToCamel = (key: string): string =>
  key.replace(/_([a-z])/g, (_match, letter: string) => letter.toUpperCase())

const camelizeTransport = (value: unknown): unknown => {
  if (Array.isArray(value)) return value.map(camelizeTransport)
  if (value === null || typeof value !== 'object') return value
  return Object.fromEntries(
    Object.entries(value).map(([key, nested]) => [snakeToCamel(key), camelizeTransport(nested)])
  )
}

/** Normalize the FastAPI snake_case response at the transport boundary. */
export const parsePostHocVerificationRecord = (value: unknown): PostHocVerificationRecord =>
  camelizeTransport(value) as PostHocVerificationRecord
