import { readFileSync } from 'node:fs'
import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'
import { render } from '@testing-library/react'
import { parseAttributedAnswer } from '@vestry/runtime-contracts'
import { expect, it } from 'vitest'

// Opt-in capture replay. No browser or synthetic ledger is involved.
const capturePath = process.env.VESTRY_ANSWER_REPLAY

it.skipIf(!capturePath)('keeps captured value bindings and assessments through rendering', () => {
  const capture = JSON.parse(readFileSync(capturePath ?? '', 'utf8'))
  const payload = Array.isArray(capture) ? capture[0] : capture
  const answer = parseAttributedAnswer({
    document: payload.document,
    attribution: payload.attribution,
  })
  const evidence = new Map(answer.attribution.evidence.map((item) => [item.evidence_id, item]))
  const assessments = new Map(answer.attribution.assessments.map((item) => [item.claim_id, item]))
  const mentions: { evidenceId: string; claimId: string }[] = []
  const collect = (value: unknown) => {
    if (Array.isArray(value)) value.forEach(collect)
    else if (value && typeof value === 'object') {
      const node = value as Record<string, unknown>
      if (node.type === 'evidence_value') {
        mentions.push({ evidenceId: String(node.evidence_id), claimId: String(node.claim_id) })
      } else Object.values(node).forEach(collect)
    }
  }
  collect(answer.document.blocks)
  expect(mentions.length).toBeGreaterThan(0)
  const view = render(
    <AttributedAnswerRenderer
      source={{
        kind: 'canonical',
        itemId: answer.document.document_id,
        revealOrigin: 'immediate',
        ...answer,
      }}
    />
  )
  const rendered = [...view.container.querySelectorAll('[data-evidence-id]')]
  expect(rendered).toHaveLength(mentions.length)
  for (const [index, mention] of mentions.entries()) {
    const item = evidence.get(mention.evidenceId)
    expect(item).toBeDefined()
    if (!item) throw new Error(`Missing evidence ${mention.evidenceId}`)
    expect(rendered[index]).toHaveAttribute('data-evidence-id', mention.evidenceId)
    expect(rendered[index]).toHaveTextContent(item.presentation?.value ?? item.display_value)
    expect(rendered[index]).toHaveAttribute(
      'data-claim-status',
      assessments.get(mention.claimId)?.status ?? 'unassessed'
    )
  }
  expect(view.container.textContent).not.toContain('(value:')
})
