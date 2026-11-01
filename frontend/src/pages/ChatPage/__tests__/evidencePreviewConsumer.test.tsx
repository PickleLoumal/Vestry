import { readFileSync } from 'node:fs'
import { AttributedAnswerRenderer, EvidenceMarkdownInline } from '@/components/widgets/AttributedAnswerRenderer'
import { createLiveEvidenceIndex, resolveLiveEvidenceReferences } from '@/components/widgets/liveEvidenceReferences'
import { cleanup, render } from '@testing-library/react'
import { materializedEvidenceFromToolOutput } from '@vestry/runtime-contracts'
import { afterEach, expect, it } from 'vitest'
import fixture from '../../../../../tests/fixtures/evidence_preview_consumer.json'
import { StreamingAgentMessage } from '../StreamingAgentMessage'
import { ChatTranscriptStore } from '../chatTranscriptStore'
import { ChatWsClient } from '@/shared/api/ws'

const evidence = materializedEvidenceFromToolOutput({ evidence: fixture.evidence })
afterEach(cleanup)

it('resolves public aliases and model references to the same evidence', () => {
  expect(evidence).toHaveLength(1)
  const index = createLiveEvidenceIndex(evidence)
  expect(resolveLiveEvidenceReferences(`v1, ${evidence[0].handle.alias}`, index)).toEqual([evidence[0], evidence[0]])
  expect(resolveLiveEvidenceReferences('v999,e_missing', index)).toEqual([])
})

it.each(['answer', 'commentary', 'tool'] as const)('renders original Markdown in %s without blessing an incorrect authored amount', (surface) => {
  const source = { kind: 'preview' as const, itemId: 'native-item', revealOrigin: 'immediate' as const, markdown: fixture.raw, liveEvidence: evidence }
  const view = render(surface === 'answer'
    ? <AttributedAnswerRenderer source={source} />
    : surface === 'commentary'
      ? <StreamingAgentMessage markdown={fixture.raw} isStreaming={false} liveEvidence={evidence} />
      : <EvidenceMarkdownInline markdown={fixture.raw} liveEvidence={evidence} />)
  const values = [...view.container.querySelectorAll('[data-evidence-id]')]
  expect(values).toHaveLength(2)
  expect(values[0]).toHaveTextContent('HKD -99.00')
  expect(values[1]).toHaveTextContent('HKD 10.00')
  for (const node of values) {
    expect(node).toHaveAttribute('data-evidence-id', evidence[0].item.evidence_id)
    expect(node).toHaveAttribute('data-claim-status', 'pending')
  }
  expect(view.container.querySelector('sup')).toHaveTextContent('1')
  expect(view.container.textContent).not.toContain(evidence[0].handle.alias)
})

// Actual wire capture stays outside the repository; no user text becomes a fixture.
const capturePath = process.env.VESTRY_EVIDENCE_STREAM_REPLAY
it.skipIf(!capturePath)('resolves all 113 captured public value aliases before canonical publication', () => {
  const capture = JSON.parse(readFileSync(capturePath ?? '', 'utf8'))
  const sid = capture.session_id
  const store = new ChatTranscriptStore()
  const client = new ChatWsClient({ onCanonicalNotification: (n, seq) => store.ingestCanonical(sid, n, seq), onSidecarEnvelope: (e) => store.ingestSidecarEnvelope(sid, e) })
  for (const frame of capture.live) {
    if (frame.method === 'vestry/answer/document') break
    ;(client as unknown as { handleMessage(data: string): unknown }).handleMessage(JSON.stringify(frame))
  }
  store.exportReplica(sid)
  const message = store.getSnapshot(sid).messages.find((m) => m.role === 'strategist')!
  const references = [...message.content.matchAll(/\]\(value:([^)]*)\)/gi)].map((m) => m[1])
  const byAlias = new Map((message.liveEvidence ?? []).map((entry) => [entry.handle.alias, entry]))
  expect(references).toHaveLength(113)
  expect(references.every((reference) => byAlias.has(reference))).toBe(true)
  const view = render(<AttributedAnswerRenderer source={{ kind: 'preview', itemId: message.answerItemId!, revealOrigin: 'immediate', markdown: message.content, liveEvidence: message.liveEvidence ?? [] }} />)
  const values = [...view.container.querySelectorAll('[data-evidence-id]')]
  expect(values).toHaveLength(references.length)
  for (const [index, node] of values.entries()) {
    expect(node).toHaveAttribute('data-evidence-id', byAlias.get(references[index])!.item.evidence_id)
    expect(node).toHaveAttribute('data-claim-status', 'pending')
  }
  store.clearAll()
})


it.each(['answer', 'commentary', 'tool'] as const)('resolves native coordinates intact in %s', surface => {
  const source = structuredClone(evidence[0])
  const manifest = structuredClone(evidence[0])
  manifest.model_ref = 'v2'
  manifest.handle.alias = 'e_result'
  manifest.item.evidence_id = 'result-evidence'
  manifest.item.metadata.vql_result = {
    presentation_id: 'a'.repeat(32), rows: [{ cells: { 'amount/net': source.item.locator } }],
    evidence_bindings: { [source.item.locator]: source.item.evidence_id },
  }
  const refs = [source, manifest]
  const coordinate = `vql://results/${'a'.repeat(32)}#/rows/0/amount~1net`
  const index = createLiveEvidenceIndex(refs)
  expect(index.get(coordinate)).toBe(source)
  expect(index.get(coordinate.replace('/rows/0/', '/rows/1/'))).toBeUndefined()
  const markdown = `Balance [value:${coordinate}].`
  const view = render(surface === 'answer'
    ? <AttributedAnswerRenderer source={{ kind: 'preview', itemId: 'native-ref', revealOrigin: 'immediate', markdown, liveEvidence: refs }} />
    : surface === 'commentary'
      ? <StreamingAgentMessage markdown={markdown} isStreaming={false} liveEvidence={refs} />
      : <EvidenceMarkdownInline markdown={markdown} liveEvidence={refs} />)
  expect(view.container.querySelector('[data-evidence-id]')).toHaveAttribute('data-evidence-id', source.item.evidence_id)
  expect(view.container).toHaveTextContent('HKD 10.00')
  expect(view.container).not.toHaveTextContent('vql://')
})
