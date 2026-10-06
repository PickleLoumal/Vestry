import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'
import { ChatWsClient } from '@/shared/api/ws'
import { act, render } from '@testing-library/react'
import { parseAttributedAnswer } from '@vestry/runtime-contracts'
import remarkGfm from 'remark-gfm'
import remarkParse from 'remark-parse'
import { unified } from 'unified'
import { afterEach, expect, it, vi } from 'vitest'
import { ChatTranscriptStore } from '../chatTranscriptStore'
import type { ChatMessage } from '../types'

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

// Opt-in real WS capture: exercise the production decoder, live projector,
// renderer and reconnect replay without browser automation or a network socket.
const streamDirectory = process.env.VESTRY_STREAM_REPLAY_DIR
const streamPaths = streamDirectory
  ? readdirSync(streamDirectory).filter((name) => /^V\d+\.json$/.test(name))
  : []

const expectAuthoredPreviewValues = (preview: ChatMessage, container: HTMLElement) => {
  // Pending links must show the authored quantity, even if a known reference
  // will later fail sign/unit validation. A source alone cannot replace it.
  const refs = new Map((preview.liveEvidence ?? []).map((entry) => [entry.model_ref, entry.item]))
  const authoredLabels = new Map<string, Set<string>>()
  type Node = { type: string; url?: string; value?: string; children?: Node[] }
  const nodeText = (node: Node): string =>
    node.value ?? (node.children ?? []).map(nodeText).join('')
  const collectLabels = (node: Node) => {
    if (node.type === 'link' && node.url?.startsWith('value:')) {
      const id = refs.get(node.url.slice(6))?.evidence_id
      if (id) {
        const labels = authoredLabels.get(id) ?? new Set<string>()
        labels.add(nodeText(node))
        authoredLabels.set(id, labels)
      }
    }
    node.children?.forEach(collectLabels)
  }
  collectLabels(unified().use(remarkParse).use(remarkGfm).parse(preview.content) as Node)
  for (const node of container.querySelectorAll('[data-evidence-id]')) {
    const labels = authoredLabels.get(node.getAttribute('data-evidence-id') ?? '')
    if (labels) expect(labels.has(node.textContent ?? '')).toBe(true)
  }
}

afterEach(() => vi.useRealTimers())

it.each(streamPaths)(
  'keeps one visible answer and matching replay for %s',
  async (name) => {
    vi.useFakeTimers()
    const path = join(streamDirectory ?? '', name)
    const capture = JSON.parse(readFileSync(path, 'utf8'))
    const session = capture.session_id as string
    const violations = vi.fn()
    const replayInto = (store: ChatTranscriptStore) => {
      const client = new ChatWsClient({
        onCanonicalNotification: (message, seq) => store.ingestCanonical(session, message, seq),
        onSidecarEnvelope: (envelope) => store.ingestSidecarEnvelope(session, envelope),
        onReplayComplete: (seq) => store.completeReplay(session, seq),
        onProtocolViolation: violations,
      })
      // Feed retained wire frames into the decoder; connect() is intentionally unused.
      return (frame: unknown) =>
        (client as unknown as { handleMessage: (data: string) => void }).handleMessage(
          JSON.stringify(frame)
        )
    }
    const store = new ChatTranscriptStore()
    const feed = replayInto(store)
    let preview: ChatMessage | undefined
    let previewLength = 0
    let verified = false
    for (const frame of capture.events) {
      if (!frame.method) continue
      if (frame.method === 'vestry/verification/updated') verified = true
      act(() => {
        feed(frame)
        vi.advanceTimersByTime(100)
      })
      const message = store.getSnapshot(session).messages.find((m) => m.role === 'strategist')
      if (!verified && message?.answerItemId && !message.document && message.content) {
        expect(message.content.length).toBeGreaterThanOrEqual(previewLength)
        previewLength = message.content.length
        preview = message
      }
    }
    expect(violations).not.toHaveBeenCalled()
    expect(preview).toBeDefined()
    expect(preview?.content.length ?? 0).toBeGreaterThan(0)
    const final = store.getSnapshot(session).messages.find((m) => m.role === 'strategist')
    expect(final?.document).toBeDefined()
    expect(final?.answerItemId).toBe(preview?.answerItemId)
    if (!preview?.answerItemId || !final?.document || !final.attribution || !final.answerItemId) {
      throw new Error('Missing captured preview or canonical answer')
    }
    const view = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: preview.answerItemId,
          revealOrigin: 'live',
          markdown: preview.content,
          liveEvidence: preview.liveEvidence ?? [],
        }}
      />
    )
    await act(async () => vi.advanceTimersByTime(10_000))
    const article = view.container.querySelector('article[data-answer-item]')
    expect(article?.textContent?.length).toBeGreaterThan(0)
    expect(article?.textContent).not.toMatch(/\[(?:value|cite):|\]\(value:/)
    expectAuthoredPreviewValues(preview, view.container)
    view.rerender(
      <AttributedAnswerRenderer
        source={{
          kind: 'canonical',
          itemId: final.answerItemId,
          revealOrigin: 'live',
          document: final.document,
          attribution: final.attribution,
        }}
      />
    )
    expect(view.container.querySelector('article[data-answer-item]')).toBe(article)
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    // Canonical binding must not blank an already visible answer and restart it.
    expect(article?.textContent?.length).toBeGreaterThan(0)
    await act(async () => vi.advanceTimersByTime(10_000))
    expect(article?.textContent).not.toMatch(/\[(?:value|cite):|\]\(value:/)
    view.unmount()

    const replay = new ChatTranscriptStore()
    const feedReplay = replayInto(replay)
    replay.beginReplay(session)
    const frames = JSON.parse(readFileSync(path.replace(/\.json$/, '-replay.json'), 'utf8'))
    act(() => {
      for (const frame of frames) if (frame.method) feedReplay(frame)
      vi.advanceTimersByTime(100)
    })
    const restored = replay.getSnapshot(session).messages.find((m) => m.role === 'strategist')
    expect(violations).not.toHaveBeenCalled()
    expect(restored?.document).toEqual(final.document)
    expect(restored?.attribution).toEqual(final.attribution)
    expect(restored?.answerItemId).toBe(final.answerItemId)
    expect(restored?.answerRevealOrigin).toBe('immediate')
  },
  30_000
)
