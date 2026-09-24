import { fireEvent, render, screen } from '@testing-library/react'
import { ArtifactPayloadSchema, GenUiDocumentSchema } from '@vestry/runtime-contracts'
import { describe, expect, it, vi } from 'vitest'
import { GenUiArtifact, latestGenUiArtifacts } from './GenUiArtifact'
import fixture from './fixture.json'

const artifact = ArtifactPayloadSchema.parse(fixture)
describe('Jev composition through the real json-render registry', () => {
  it('renders the backend artifact and exposes exact data with evidence callbacks', () => {
    const select = vi.fn()
    render(
      <GenUiArtifact
        artifact={artifact}
        renderEvidence={(id, value) => (
          <button type="button" onClick={() => select(id)}>
            {value}
          </button>
        )}
      />
    )
    expect(screen.getAllByText('View data and sources')).toHaveLength(5)
    expect(screen.getAllByRole('figure', { name: /over time chart/ })).toHaveLength(2)
    expect(screen.getAllByRole('figure', { name: /pie chart/ })).toHaveLength(3)
    fireEvent.click(screen.getAllByRole('button')[0])
    expect(select).toHaveBeenCalledWith(expect.stringMatching(/^ev_/))
    expect(screen.queryByText('Approve')).not.toBeInTheDocument()
  })
  it('rejects injected action/component fields before they reach the registry', () => {
    const ui = structuredClone(fixture.content.data)
    Object.assign(ui.spec.elements.root, { on: { click: { action: 'approve' } } })
    expect(
      ArtifactPayloadSchema.safeParse({ ...fixture, content: { kind: 'inline', data: ui } }).success
    ).toBe(false)
  })
  it('deduplicates retry artifacts and keeps only the newest view revision', () => {
    const next = structuredClone(artifact)
    if (next.content.kind !== 'inline') throw new Error('inline fixture required')
    const ui = GenUiDocumentSchema.parse(next.content.data)
    next.content.data = { ...ui, revision: 2 }
    next.artifact_id = 'second'
    expect(latestGenUiArtifacts([artifact, next, artifact])).toEqual([next])
  })
})

import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'
import type { AttributedAnswer } from '@vestry/runtime-contracts'
import answerFixture from './answer.fixture.json'

it('shows charts before text arrives, then publishes once with the existing source popover', () => {
  const answer = answerFixture as unknown as AttributedAnswer
  const { rerender } = render(
    <AttributedAnswerRenderer
      source={{
        kind: 'preview',
        itemId: 'pending:genui',
        markdown: '',
        liveEvidence: [],
        revealOrigin: 'history',
      }}
      artifacts={[artifact]}
    />
  )
  expect(screen.getAllByText('View data and sources')).toHaveLength(5)
  rerender(
    <AttributedAnswerRenderer
      source={{
        kind: 'canonical',
        itemId: 'answer:genui',
        document: answer.document,
        attribution: answer.attribution,
        revealOrigin: 'history',
      }}
      artifacts={[artifact]}
    />
  )
  expect(screen.getAllByText('View data and sources')).toHaveLength(5)
  fireEvent.click(screen.getAllByRole('button', { name: /View source: Budget history/ })[0])
  expect(screen.getByRole('dialog')).toBeInTheDocument()
})
