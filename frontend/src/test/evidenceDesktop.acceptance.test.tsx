import { readFileSync } from 'node:fs'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'
import { safeParseRuntimeStreamEvent } from '@/shared/api/streaming'

const runPath = process.env.VESTRY_EVIDENCE_RUN
const replayPath = process.env.VESTRY_EVIDENCE_REPLAY
const sourceLabel = process.env.VESTRY_EVIDENCE_LABEL
const calculationLabel = process.env.VESTRY_SOURCE_CALCULATION_LABEL
afterEach(cleanup)

function inspectEvidence(evidenceId: string) {
  const node = Array.from(document.querySelectorAll('[data-evidence-id]')).find(
    (element) => element.getAttribute('data-evidence-id') === evidenceId
  )
  const trigger = node?.closest('button')
  expect(trigger, evidenceId).toBeDefined()
  fireEvent.click(trigger!)
}

it.skipIf(!runPath || !replayPath)('preserves actual source confidence from live tools through canonical publication and replay', async () => {
  const run = JSON.parse(readFileSync(runPath!, 'utf8'))
  const replay = JSON.parse(readFileSync(replayPath!, 'utf8'))
  const published = run.events.find((frame: any) => frame.method === 'vestry/answer/document' && frame.params.run_id === run.turn_id)
  const referencedEvidence = new Set<string>()
  function collectReferences(value: unknown) {
    if (!value || typeof value !== 'object') return
    if ('type' in value && value.type === 'evidence_value' && 'evidence_id' in value) {
      referencedEvidence.add(String(value.evidence_id))
    }
    for (const child of Object.values(value)) collectReferences(child)
  }
  collectReferences(published.params.document)
  const toolEvidence = run.events
    .filter((frame: any) => frame.method === 'vestry/tool/result')
    .flatMap((frame: any) => frame.params.output?.evidence ?? [])
  const live = toolEvidence.find((entry: any) =>
    (!sourceLabel || entry.item.label === sourceLabel) &&
    entry.item.metadata.confidence_basis === 'source_value_match' &&
    referencedEvidence.has(entry.item.evidence_id)
  )
  expect(live).toBeDefined()
  expect(live.item.confidence).toBe(1)
  expect(live.item.metadata.confidence_basis).toBe('source_value_match')
  render(<AttributedAnswerRenderer source={{ kind: 'preview', itemId: 'actual-source-preview', revealOrigin: 'immediate', markdown: `${live.item.label}: [value:${live.model_ref}].`, liveEvidence: toolEvidence }} />)
  expect(screen.getByText(live.item.display_value)).toBeInTheDocument()
  inspectEvidence(live.item.evidence_id)
  expect(await screen.findByLabelText('Confidence: 100%')).toHaveAttribute('title', 'Source value match: 100%')
  cleanup()
  if (calculationLabel) {
    const calculated = toolEvidence.find((entry: any) => entry.item.label === calculationLabel)
    expect(calculated).toBeDefined()
    expect(calculated.item.confidence).toBe(1)
    expect(calculated.item.metadata.confidence_basis).toBe('source_calculation_match')
    render(<AttributedAnswerRenderer source={{ kind: 'preview', itemId: 'actual-calculation-preview', revealOrigin: 'immediate', markdown: `[value:${calculated.model_ref}].`, liveEvidence: toolEvidence }} />)
    inspectEvidence(calculated.item.evidence_id)
    expect(await screen.findByLabelText('Confidence: 100%')).toHaveAttribute('title', 'Source calculation match: 100%')
    cleanup()
  }
  const stored = replay.find((frame: any) => frame.method === 'vestry/answer/document' && frame.params.run_id === run.turn_id)
  expect(stored.params.document).toEqual(published.params.document)
  expect(stored.params.attribution).toEqual(published.params.attribution)
  const parsed = safeParseRuntimeStreamEvent({ ...stored.params, event: 'answer_document' })
  expect(parsed.success ? [] : parsed.error.issues).toEqual([])
  if (!parsed.success || parsed.data.event !== 'answer_document') return
  render(<AttributedAnswerRenderer source={{ kind: 'canonical', itemId: parsed.data.final_response_identity.item_id, revealOrigin: 'immediate', document: parsed.data.document, attribution: parsed.data.attribution }} />)
  inspectEvidence(live.item.evidence_id)
  expect(await screen.findByLabelText('Confidence: 100%')).toBeInTheDocument()
  cleanup()

  const derived = parsed.data.attribution.evidence.find((entry: any) =>
    entry.kind === 'calculation' && referencedEvidence.has(entry.evidence_id)
  )
  expect(derived).toBeDefined()
  expect(derived!.confidence).toBe(1)
  expect(parsed.data.attribution.formulas.some((formula: any) =>
    formula.output_evidence_id === derived!.evidence_id
  )).toBe(true)
  render(<AttributedAnswerRenderer source={{ kind: 'canonical', itemId: parsed.data.final_response_identity.item_id, revealOrigin: 'immediate', document: parsed.data.document, attribution: parsed.data.attribution }} />)
  inspectEvidence(derived!.evidence_id)
  expect(await screen.findByLabelText('Confidence: 100%')).toBeInTheDocument()
  cleanup()

  // Check every actually published source-backed value, not a same-number
  // prefetch item or just one representative from a large answer.
  const { container } = render(<AttributedAnswerRenderer source={{ kind: 'canonical', itemId: parsed.data.final_response_identity.item_id, revealOrigin: 'immediate', document: parsed.data.document, attribution: parsed.data.attribution }} />)
  const publishedSourceValues = parsed.data.attribution.evidence.filter((entry: any) =>
    referencedEvidence.has(entry.evidence_id) &&
    ['source_value_match', 'source_calculation_match'].includes(entry.metadata.confidence_basis)
  )
  expect(publishedSourceValues.length).toBeGreaterThan(0)
  for (const item of publishedSourceValues) {
    expect(item.confidence, item.label).not.toBeNull()
    const node = Array.from(container.querySelectorAll('[data-evidence-id]')).find(
      (element) => element.getAttribute('data-evidence-id') === item.evidence_id
    )
    const trigger = node?.closest('button')
    expect(trigger, item.label).toBeDefined()
    fireEvent.click(trigger!)
    const dialog = await screen.findByRole('dialog')
    const meter = within(dialog).getByLabelText(`Confidence: ${Math.round(item.confidence! * 100)}%`)
    expect(meter).toHaveAttribute('title', expect.stringContaining(
      item.metadata.confidence_basis === 'source_value_match' ? 'Source value match:' : 'Source calculation match:'
    ))
    fireEvent.keyDown(dialog, { key: 'Escape' })
  }
})
