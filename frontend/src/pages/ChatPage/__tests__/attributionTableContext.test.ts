import { sha256 } from '@noble/hashes/sha256'
import { bytesToHex } from '@noble/hashes/utils'
import { AttributedAnswerSchema, canonicalJsonString } from '@vestry/runtime-contracts'
import { describe, expect, it } from 'vitest'

import contextualTableAnswer from '@/test/fixtures/contextualTableAnswer.json'

const rehash = (answer: typeof contextualTableAnswer) => {
  const { graph_hash: _, ...payload } = answer.attribution
  answer.attribution.graph_hash = bytesToHex(
    sha256(new TextEncoder().encode(canonicalJsonString(payload)))
  )
}

describe('table claim context contract', () => {
  it('accepts the Python compiler graph with section, column, and right-hand row context', () => {
    const answer = AttributedAnswerSchema.parse(contextualTableAnswer)
    expect(answer.attribution.claims[0].claim_text).toBe(
      '[section: 历史口径; column: 金额; row: 房租] 100.00 HKD'
    )
    expect(answer.attribution.answer_spans[0].quote).toBe('100.00 HKD')
    expect(answer).toEqual(contextualTableAnswer)
  })

  it('keeps the old cell-only graph and hash unchanged when parsing history', () => {
    const old = structuredClone(contextualTableAnswer)
    old.attribution.claims[0].claim_text = old.attribution.answer_spans[0].quote
    rehash(old)
    expect(AttributedAnswerSchema.parse(old)).toEqual(old)
  })

  it('rejects a contextual claim that is not derived from the actual table', () => {
    const altered = structuredClone(contextualTableAnswer)
    altered.attribution.claims[0].claim_text = '[section: Invented] 100.00 HKD'
    rehash(altered)
    expect(AttributedAnswerSchema.safeParse(altered).success).toBe(false)
  })
})
