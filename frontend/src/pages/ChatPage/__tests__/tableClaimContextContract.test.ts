import { sha256 } from '@noble/hashes/sha256'
import { bytesToHex } from '@noble/hashes/utils'
import {
  AttributedAnswerSchema,
  canonicalJsonString,
  parseAttributedAnswer,
} from '@vestry/runtime-contracts'
import { describe, expect, it } from 'vitest'
import fixture from '../../../../../tests/fixtures/typed_table_claim_context.json'

describe('Python-authored table context contract', () => {
  it('keeps bound names, dates and accounts as row context, excluding amounts', () => {
    const answer = parseAttributedAnswer(fixture.answer)
    expect(answer).toEqual(fixture.answer)
    const amount = answer.attribution.claims.find((claim) =>
      claim.claim_text.endsWith('100.00 HKD/month')
    )
    expect(amount?.claim_text).toBe(
      '[section: Schedule; column: Amount; row: Example plan; row: 2026-11-02; row: Example account] 100.00 HKD/month'
    )
  })

  it('still rejects a rehashed graph that invents a row context', () => {
    const answer = structuredClone(fixture.answer)
    answer.attribution.claims[0].claim_text = answer.attribution.claims[0].claim_text.replace(
      'Example account',
      'Invented account'
    )
    const { graph_hash: oldHash, ...graph } = answer.attribution
    answer.attribution.graph_hash = bytesToHex(
      sha256(new TextEncoder().encode(canonicalJsonString(graph)))
    )
    expect(answer.attribution.graph_hash).not.toBe(oldHash)
    const parsed = AttributedAnswerSchema.safeParse(answer)
    expect(parsed.success).toBe(false)
    if (!parsed.success)
      expect(parsed.error.issues).toEqual([
        expect.objectContaining({
          message: expect.stringContaining('text differs from its answer span'),
        }),
      ])
  })
})
