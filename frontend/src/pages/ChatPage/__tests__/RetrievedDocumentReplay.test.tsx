import { readFileSync } from 'node:fs'
import { render } from '@testing-library/react'
import { expect, it } from 'vitest'
import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'
import { parseAttributedAnswer } from '@vestry/runtime-contracts'

// Actual source snapshots, compiled into citation probes by the backend.
// This checks transport/rendering; the probes are not model quality acceptance.
const capturePath = process.env.VESTRY_DOCUMENT_REPLAY

it.skipIf(!capturePath)('renders captured document quotes through the canonical contract', () => {
  const answer = parseAttributedAnswer(JSON.parse(readFileSync(capturePath!, 'utf8')))
  expect(answer.attribution.sources.length).toBeGreaterThan(0)
  expect(answer.attribution.sources.every((source) => source.source_kind === 'document')).toBe(true)
  expect(answer.attribution.evidence.every((item) => item.kind === 'quote' && !item.quantity)).toBe(true)
  const view = render(
    <AttributedAnswerRenderer
      source={{
        kind: 'canonical',
        itemId: answer.document.document_id,
        revealOrigin: 'immediate',
        document: answer.document,
        attribution: answer.attribution,
      }}
    />
  )
  const renderedText = view.container.textContent?.replace(/\s+/g, ' ')
  for (const item of answer.attribution.evidence) {
    expect(renderedText).toContain(item.label.replace(/\s+/g, ' '))
  }
  expect(view.container.textContent).not.toContain('[cite:')
})
