import { ChatSourceLinkContext } from '@/components/chat/ChatSourceLink'
import * as runtimeContracts from '@vestry/runtime-contracts'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import type { ReactElement } from 'react'
import { act, fireEvent, render as rtlRender, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ZodError } from 'zod'

import type { PostHocVerificationResult } from '@/shared/api/posthocVerification'
import {
  type AttributedAnswer,
  parseAttributedAnswer,
  type MaterializedToolEvidence,
} from '@vestry/runtime-contracts'

import { AttributedAnswerRenderer, type AttributedAnswerSource } from './AttributedAnswerRenderer'

const customFetchBlobMock = vi.hoisted(() => vi.fn())
const ArtifactIntegrityErrorMock = vi.hoisted(
  () =>
    class ArtifactIntegrityError extends Error {
      constructor(message: string) {
        super(message)
        this.name = 'ArtifactIntegrityError'
      }
    }
)
const createObjectURLMock = vi.hoisted(() => vi.fn(() => 'blob:analysis-artifact'))
const revokeObjectURLMock = vi.hoisted(() => vi.fn())

vi.mock('@/shared/api/fetcher', () => ({
  ArtifactIntegrityError: ArtifactIntegrityErrorMock,
  customFetchBlob: customFetchBlobMock,
}))
Object.defineProperties(URL, {
  createObjectURL: { configurable: true, value: createObjectURLMock },
  revokeObjectURL: { configurable: true, value: revokeObjectURLMock },
})

const render = (ui: ReactElement) => rtlRender(ui, {
  wrapper: ({ children }) => (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  ),
})

const HASH = 'a'.repeat(64)

const postHocVerification: PostHocVerificationResult = {
  schemaVersion: 2,
  verificationId: 'verification-1',
  interactionId: 'interaction-1',
  graphId: 'graph_run-1',
  graphHash: HASH,
  runId: 'run-1',
  sessionId: 'session-1',
  documentId: 'doc_run-1',
  documentRevision: 1,
  algorithmVersion: 'test',
  inputDigest: HASH,
  status: 'passed',
  generatedConfidence: 1,
  verifiedConfidence: 1,
  checkedCitationCount: 1,
  checkedNumericEvidenceCount: 1,
  citations: [
    {
      citationGroupId: 'cg_cash',
      evidenceIds: ['ev_run-1_cash'],
      generatedConfidence: 1,
      verifiedConfidence: 1,
      status: 'passed',
      reasonCodes: [],
    },
  ],
  evidence: [
    {
      evidenceId: 'ev_run-1_cash',
      claimIds: ['cl_cash'],
      generatedConfidence: 1,
      verifiedConfidence: 1,
      status: 'passed',
      reasonCodes: [],
      checks: [],
    },
  ],
}

const answer = {
  document: {
    schema_version: 2,
    document_id: 'doc_run-1',
    revision: 1,
    visibility: 'user',
    blocks: [
      {
        type: 'heading',
        block_id: 'b_heading',
        level: 2,
        inlines: [{ type: 'text', node_id: 'n_heading', text: 'Cash runway', marks: [] }],
      },
      {
        type: 'paragraph',
        block_id: 'b_claim',
        inlines: [
          { type: 'text', node_id: 'n_prefix', text: 'Available cash is ', marks: [] },
          {
            type: 'evidence_value',
            node_id: 'n_value',
            mention_id: 'm_value',
            evidence_id: 'ev_run-1_cash',
            claim_id: 'cl_cash',
            edge_id: 'edge_cash',
            marks: ['strong'],
          },
          { type: 'text', node_id: 'n_suffix', text: '.', marks: [] },
          {
            type: 'terminal_citation',
            node_id: 'n_citation',
            citation_group_id: 'cg_cash',
          },
        ],
      },
      {
        type: 'blockquote',
        block_id: 'b_quote',
        blocks: [
          {
            type: 'list',
            block_id: 'b_list',
            ordered: false,
            start: null,
            items: [
              {
                item_id: 'li_1',
                blocks: [
                  {
                    type: 'paragraph',
                    block_id: 'b_nested',
                    inlines: [
                      {
                        type: 'text',
                        node_id: 'n_nested',
                        text: 'Keep six months liquid.',
                        marks: [],
                      },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
    ],
    plain_text: 'Cash runway\nAvailable cash is HKD 40,000.\nKeep six months liquid.',
    digest: HASH,
  },
  attribution: {
    schema_version: 4,
    graph_id: 'graph_run-1',
    run_id: 'run-1',
    session_id: 'session-1',
    document_id: 'doc_run-1',
    revision: 1,
    sources: [
      {
        source_id: 'src_ledger',
        source_kind: 'ledger',
        title: 'Cash accounts',
        source_revision: 'ledger:42',
        captured_at: '2026-07-20T10:00:00Z',
        uri: '/accounts',
        content_hash: HASH,
        metadata: {},
      },
    ],
    evidence: [
      {
        evidence_id: 'ev_run-1_cash',
        origin_run_id: 'run-1',
        origin_call_id: 'call_cash',
        tool_name: 'ledger_accounts_read',
        source: 'ledger',
        kind: 'fact',
        label: 'Available cash',
        display_value: 'HKD 40,000',
        quantity: {
          decimal_value: '40000',
          dimension: 'currency',
          canonical_unit: 'HKD',
          currency: 'HKD',
          per_unit: null,
          measure: 'available_cash',
          entity_scope: 'household',
          temporal_scope: '2026-07-20',
          aggregation: 'sum',
          scenario_id: null,
        },
        source_revision: 'ledger:42',
        locator: 'accounts.available_cash',
        captured_at: '2026-07-20T10:00:00Z',
        confidence: 1,
        source_span_ids: ['es_cash'],
        metadata: {},
      },
      {
        evidence_id: 'ev_run-1_expense',
        origin_run_id: 'run-1',
        origin_call_id: 'call_expense',
        tool_name: 'analysis_exec',
        source: 'ledger',
        kind: 'fact',
        label: 'Monthly expense',
        display_value: 'HKD 8,000',
        quantity: null,
        source_revision: 'ledger:42',
        locator: 'expenses.monthly',
        captured_at: '2026-07-20T10:00:00Z',
        confidence: 1,
        source_span_ids: ['es_expense'],
        metadata: {},
      },
    ],
    evidence_spans: [
      {
        kind: 'structured',
        span_id: 'es_cash',
        source_id: 'src_ledger',
        source_revision: 'ledger:42',
        locator: 'accounts.available_cash',
        record_key: 'cash',
      },
      {
        kind: 'structured',
        span_id: 'es_expense',
        source_id: 'src_ledger',
        source_revision: 'ledger:42',
        locator: 'expenses.monthly',
        record_key: 'expense',
      },
    ],
    claims: [
      {
        claim_id: 'cl_cash',
        ordinal: 0,
        claim_text: 'Available cash is HKD 40,000.',
        answer_span_id: 'as_cash',
        claim_type: 'numeric',
        verifiability: 'verifiable',
        entity_scope: 'household',
        temporal_scope: '2026-07-20',
        polarity: 'positive',
      },
    ],
    answer_spans: [
      {
        span_id: 'as_cash',
        claim_id: 'cl_cash',
        start: {
          block_id: 'b_claim',
          container_id: 'b_claim',
          leaf_id: 'n_prefix',
          utf8_offset: 0,
          affinity: 'before',
        },
        end: {
          block_id: 'b_claim',
          container_id: 'b_claim',
          leaf_id: 'n_suffix',
          utf8_offset: 1,
          affinity: 'after',
        },
        quote: 'Available cash is HKD 40,000.',
        quote_hash: HASH,
      },
    ],
    sentence_spans: [
      {
        span_id: 'ss_cash',
        citation_group_id: 'cg_cash',
        start: {
          block_id: 'b_claim',
          container_id: 'b_claim',
          leaf_id: 'n_prefix',
          utf8_offset: 0,
          affinity: 'before',
        },
        end: {
          block_id: 'b_claim',
          container_id: 'b_claim',
          leaf_id: 'n_suffix',
          utf8_offset: 1,
          affinity: 'after',
        },
        quote: 'Available cash is HKD 40,000.',
        quote_hash: HASH,
      },
    ],
    citation_groups: [
      {
        citation_group_id: 'cg_cash',
        ordinal: 0,
        sentence_span_id: 'ss_cash',
        claim_ids: ['cl_cash'],
        edge_ids: ['edge_cash'],
      },
    ],
    edges: [
      {
        edge_id: 'edge_cash',
        claim_id: 'cl_cash',
        relation: 'supports',
        support_mode: 'joint',
        bindings: [
          {
            evidence_id: 'ev_run-1_cash',
            value_mention_ids: ['m_value'],
            evidence_span_ids: ['es_cash'],
            role: 'premise',
            necessity: 'necessary',
          },
          {
            evidence_id: 'ev_run-1_expense',
            value_mention_ids: [],
            evidence_span_ids: ['es_expense'],
            role: 'context',
            necessity: 'necessary',
          },
        ],
        formula_id: null,
        confidence: 1,
        evaluator: 'deterministic',
        explanation: 'Jointly establishes liquidity and burn rate.',
      },
    ],
    assessments: [
      {
        assessment_id: 'assessment_cash',
        claim_id: 'cl_cash',
        status: 'verified_direct',
        edge_ids: ['edge_cash'],
        confidence: 1,
        reason_codes: [],
        authoritative: true,
      },
    ],
    formulas: [],
    issues: [],
    metrics: [{ name: 'claim_coverage', numerator: 1, denominator: 1, value: '1' }],
    graph_hash: HASH,
  },
}

const canonicalSource = (
  candidate: unknown
): Extract<AttributedAnswerSource, { kind: 'canonical' }> => {
  const canonical = parseAttributedAnswer(candidate)
  return {
    kind: 'canonical',
    itemId: canonical.document.document_id,
    revealOrigin: 'immediate',
    document: canonical.document,
    attribution: canonical.attribution,
  }
}

afterEach(() => {
  vi.useRealTimers()
  customFetchBlobMock.mockReset()
  createObjectURLMock.mockClear()
  revokeObjectURLMock.mockClear()
})

const finishPreviewReveal = async () => {
  for (let frame = 0; frame < 100; frame += 1) {
    await act(async () => {
      vi.advanceTimersByTime(16)
    })
  }
}

describe('AttributedAnswerRenderer', () => {
  it('mounts one empty answer root before the first preview characters are revealed', async () => {
    vi.useFakeTimers()
    const markdown = 'Available cash is HKD 40,000, with enough runway for a careful next step.'
    const { container } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: 'assistant-1',
          revealOrigin: 'live',
          markdown,
          liveEvidence: [],
        }}
        className="answer-shell"
      />
    )

    const article = container.querySelector('article')
    expect(article).toHaveClass('answer-shell')
    expect(article).toHaveAttribute('data-answer-item', 'assistant-1')
    expect(article).toHaveAttribute('data-answer-source', 'preview')
    expect(article).toHaveAttribute('aria-busy', 'true')
    expect(article).toHaveTextContent('')

    await act(async () => {
      vi.advanceTimersByTime(16)
    })
    expect(article?.textContent?.length).toBeGreaterThan(0)
    expect(article).not.toHaveTextContent(markdown)

    await finishPreviewReveal()
    expect(article).toHaveTextContent(markdown)
  })

  it('keeps the live cursor when a pending identity becomes the canonical item', async () => {
    vi.useFakeTimers()
    const markdown = 'Available cash is HKD 40,000, with enough runway for a careful next step.'
    const { container, rerender } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: 'pending:2',
          revealOrigin: 'live',
          markdown: '',
          liveEvidence: [],
        }}
      />
    )
    expect(container.querySelector('article')).toBeNull()

    rerender(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: 'assistant-1',
          revealOrigin: 'immediate',
          markdown,
          liveEvidence: [],
        }}
      />
    )
    const article = container.querySelector('article')
    expect(article).toHaveAttribute('data-answer-item', 'assistant-1')
    expect(article).toHaveTextContent('')

    await act(async () => {
      vi.advanceTimersByTime(16)
    })
    expect(article?.textContent?.length).toBeGreaterThan(0)
    expect(article).not.toHaveTextContent(markdown)
  })

  it('keeps the article and structural paragraph nodes across preview to canonical upgrade', async () => {
    vi.useFakeTimers()
    const canonical = structuredClone(answer) as unknown as AttributedAnswer
    canonical.document.blocks = [canonical.document.blocks[1]]
    canonical.document.plain_text = 'Available cash is HKD 40,000.'
    const preview = 'Available cash is HKD 40,000.'
    const { container, rerender } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: 'assistant-1',
          revealOrigin: 'live',
          markdown: preview,
          liveEvidence: [],
        }}
      />
    )

    await act(async () => {
      vi.advanceTimersByTime(16)
    })
    const articleBefore = container.querySelector('article')
    const paragraphBefore = container.querySelector('p')
    expect(articleBefore).not.toBeNull()
    expect(paragraphBefore).not.toBeNull()

    rerender(
      <AttributedAnswerRenderer
        source={{
          kind: 'canonical',
          itemId: 'assistant-1',
          revealOrigin: 'live',
          document: canonical.document,
          attribution: canonical.attribution,
        }}
      />
    )

    expect(container.querySelector('article')).toBe(articleBefore)
    expect(container.querySelector('p')).toBe(paragraphBefore)
    expect(articleBefore).toHaveAttribute('data-answer-source', 'canonical')

    await finishPreviewReveal()

    expect(container.querySelector('article')).toBe(articleBefore)
    expect(container.querySelector('p')).toBe(paragraphBefore)
    expect(articleBefore).toHaveAttribute('data-answer-source', 'canonical')
    expect(articleBefore).toHaveAttribute('data-answer-document', 'doc_run-1')
    expect(articleBefore).not.toHaveAttribute('aria-busy')
    expect(
      screen.getByRole('button', { name: 'Inspect evidence for Available cash' })
    ).toBeVisible()
  })

  it('reveals a canonical-first live identity when document and terminal batch before mount', async () => {
    vi.useFakeTimers()
    const canonical = answer as unknown as AttributedAnswer
    const { container } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'canonical',
          itemId: 'assistant-canonical-first',
          revealOrigin: 'live',
          document: canonical.document,
          attribution: canonical.attribution,
        }}
      />
    )

    const article = container.querySelector('article')
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    expect(article).toHaveTextContent('Cash runway')
    expect(article?.textContent?.length).toBeLessThanOrEqual(12)

    await act(async () => {
      vi.advanceTimersByTime(16)
    })
    expect(article?.textContent?.length).toBeGreaterThan(0)
    expect(article).not.toHaveTextContent(canonical.document.plain_text)

    await finishPreviewReveal()
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    expect(article).toHaveTextContent('Cash runway')
  })

  it('preserves library Markdown semantics, alignment and the existing table shell', async () => {
    vi.useFakeTimers()
    render(<AttributedAnswerRenderer source={{
      kind: 'preview', itemId: 'markdown-library-preview', revealOrigin: 'live', liveEvidence: [],
      markdown: '##### Detail\n\n- [x] Done\n- [ ] Pending\n\n| Left | Right |\n| :--- | ---: |\n| a | b |\n\n[Reference][guide]\n\n[guide]: https://example.com/guide',
    }} />)
    await finishPreviewReveal()
    expect(screen.getByRole('heading', { level: 5, name: 'Detail' })).toBeVisible()
    expect(screen.getAllByRole('checkbox').map((input) => (input as HTMLInputElement).checked)).toEqual([true, false])
    expect(screen.getByRole('columnheader', { name: 'Right' })).toHaveStyle({ textAlign: 'right' })
    expect(screen.getByRole('cell', { name: 'b' })).toHaveStyle({ textAlign: 'right' })
    expect(screen.getByRole('table').parentElement).toHaveClass('vestry-data-table-shell', 'vestry-chat-table-shell')
    expect(screen.getByRole('link', { name: 'Reference' })).toHaveAttribute('href', 'https://example.com/guide')
  })

  it('renders cached blocks and table rows identically to a fresh preview after every append', () => {
    const preview = (markdown: string) => <AttributedAnswerRenderer source={{
      kind: 'preview', itemId: 'incremental', revealOrigin: 'immediate', markdown, liveEvidence: [],
    }} />
    let markdown = 'See [guide][ref].\n\n- [x] Ready\n- [ ] Waiting\n\n' +
      '| Left | Right |\n| :--- | ---: |\n| a | **b** |\n|  | c |'
    const stream = render(preview(markdown))
    const paragraph = stream.container.querySelector('p')
    const firstRow = stream.container.querySelector('tbody tr')
    for (const delta of ['\n| d | ', '`e` |', '\n\nNext paragraph.', '\n\n[ref]: https://example.com/']) {
      markdown += delta
      stream.rerender(preview(markdown))
      const fresh = render(preview(markdown))
      const body = (node: HTMLElement) => node.querySelector('article')?.innerHTML
      expect(body(stream.container)).toBe(body(fresh.container))
      expect(stream.container.querySelector('p')).toBe(paragraph)
      expect(stream.container.querySelector('tbody tr')).toBe(firstRow)
      fresh.unmount()
    }
    expect(within(stream.container).getByRole('link', { name: 'guide' })).toHaveAttribute('href', 'https://example.com/')
  })

  it('continues the same reveal cursor when canonical text extends a partial preview', async () => {
    vi.useFakeTimers()
    const canonical = answer as unknown as AttributedAnswer
    const { container, rerender } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: 'assistant-growing-answer',
          revealOrigin: 'live',
          markdown: '## Cash runway\n\nAvailable cash',
          liveEvidence: [],
        }}
      />
    )

    await act(async () => {
      vi.advanceTimersByTime(16)
    })
    const article = container.querySelector('article')
    const revealedBeforeCanonical = article?.textContent ?? ''
    expect(revealedBeforeCanonical.length).toBeGreaterThan(0)

    rerender(
      <AttributedAnswerRenderer
        source={{
          kind: 'canonical',
          itemId: 'assistant-growing-answer',
          revealOrigin: 'live',
          document: canonical.document,
          attribution: canonical.attribution,
        }}
      />
    )

    expect(container.querySelector('article')).toBe(article)
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    expect(article?.textContent).toContain(revealedBeforeCanonical)
    expect(article).not.toHaveTextContent(canonical.document.plain_text)

    await finishPreviewReveal()
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    expect(article).toHaveTextContent('Keep six months liquid.')
  })

  it('keeps the visible cursor and structural DOM across formatted preview to canonical upgrade', async () => {
    vi.useFakeTimers()
    const canonical = structuredClone(answer) as unknown as AttributedAnswer
    const citationEdge = canonical.attribution.edges.find((edge) => edge.edge_id === 'edge_cash')
    if (!citationEdge) throw new Error('Expected canonical citation edge')
    const extraEvidence = Array.from({ length: 8 }, (_, index) => ({
      ...structuredClone(canonical.attribution.evidence[1]),
      evidence_id: `ev_run-1_extra_${index + 3}`,
      locator: `expenses.extra_${index + 3}`,
    }))
    canonical.attribution.evidence.push(...extraEvidence)
    citationEdge.bindings.push(
      ...extraEvidence.map((item) => ({
        ...structuredClone(citationEdge.bindings[1]),
        evidence_id: item.evidence_id,
      }))
    )
    const liveEvidence: MaterializedToolEvidence[] = canonical.attribution.evidence.map(
      (item, index) => ({
        model_ref: `v${index + 1}`,
        handle: {
          alias: `e_${String(index + 1).padStart(20, '0')}`,
          evidence_id: item.evidence_id,
          display_value: item.display_value,
        },
        item,
      })
    )
    const citationReferences = liveEvidence.map((item) => item.model_ref).join(',')
    const preview = [
      '## Cash runway',
      '',
      `Available cash is **[HKD 40,000](value:v1)**.[cite:${citationReferences}]`,
      '',
      '> - [Keep six months liquid.](https://example.com/market)',
    ].join('\n')
    const quote = canonical.document.blocks[2]
    if (quote?.type !== 'blockquote') throw new Error('Expected canonical blockquote')
    const listBlock = quote.blocks[0]
    if (listBlock?.type !== 'list') throw new Error('Expected canonical list')
    const nestedParagraph = listBlock.items[0]?.blocks[0]
    if (nestedParagraph?.type !== 'paragraph') throw new Error('Expected nested paragraph')
    nestedParagraph.inlines = [
      {
        type: 'link',
        node_id: 'n_nested',
        href: 'https://example.com/market',
        text: 'Keep six months liquid.',
        title: null,
        marks: [],
      },
    ]

    const { container, rerender } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: 'assistant-formatted',
          revealOrigin: 'live',
          markdown: preview,
          liveEvidence,
        }}
      />
    )
    await finishPreviewReveal()

    const article = container.querySelector('article')
    const heading = container.querySelector('h2')
    const valueParagraph = container.querySelector('[data-answer-structural-path$="block.1"]')
    const list = container.querySelector('ul')
    const visibleBeforeCanonical = article?.textContent ?? ''
    expect(visibleBeforeCanonical).toBe(
      'Cash runwayAvailable cash is HKD 40,000.10Keep six months liquid.'
    )

    rerender(
      <AttributedAnswerRenderer
        source={{
          kind: 'canonical',
          itemId: 'assistant-formatted',
          revealOrigin: 'live',
          document: canonical.document,
          attribution: canonical.attribution,
        }}
      />
    )

    expect(container.querySelector('article')).toBe(article)
    expect(container.querySelector('h2')).toBe(heading)
    expect(container.querySelector('[data-answer-structural-path$="block.1"]')).toBe(valueParagraph)
    expect(container.querySelector('ul')).toBe(list)
    expect(container.querySelector('a')).toHaveAttribute('href', 'https://example.com/market')
    expect(article?.textContent).toBe(visibleBeforeCanonical)
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    expect(article).not.toHaveAttribute('aria-busy')
  })

  it('renders materialized preview evidence through the shared evidence inspector', async () => {
    vi.useFakeTimers()
    const item = (answer as unknown as AttributedAnswer).attribution.evidence[0]
    const liveEvidence: MaterializedToolEvidence[] = [
      {
        model_ref: 'v1',
        handle: {
          alias: `e_${'a'.repeat(20)}`,
          evidence_id: item.evidence_id,
          display_value: item.display_value,
        },
        item,
      },
    ]
    render(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: 'assistant-1',
          revealOrigin: 'live',
          markdown: 'Available cash is [HKD 40,000](value:v1).',
          liveEvidence,
        }}
      />
    )

    await finishPreviewReveal()
    const trigger = screen.getByRole('button', { name: 'Inspect evidence for Available cash' })
    expect(trigger).toHaveTextContent('HKD 40,000')
    fireEvent.click(trigger)
    expect(screen.getByRole('dialog', { name: 'Evidence for Available cash' })).toBeVisible()
  })

  it('renders a persisted canonical source immediately without a reveal phase', () => {
    const canonical = answer as unknown as AttributedAnswer
    const { container } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'canonical',
          itemId: 'assistant-history-1',
          revealOrigin: 'immediate',
          document: canonical.document,
          attribution: canonical.attribution,
        }}
      />
    )

    expect(container.querySelector('article')).toHaveAttribute('data-answer-source', 'canonical')
    expect(screen.getByRole('heading', { name: 'Cash runway' })).toBeVisible()
  })

  it.each([
    ['Monthly income is [value:v1].', '40,000', 1],
    ['April [HKD 40,000](value:v1), May [HKD 40,000](value:v1).', '40,000', 2],
    ['Income [40000 港元](value:v1).', '40000', 1],
    ['Income [40,000](value:v1).', '40,000', 1],
    ['Income [HKD 99](value:v1).', '99', 1],
    ['Change [−40,000 HKD](value:v1).', '−40,000', 1],
    ['Income [HKD 99](value:v999).', '99', 1],
    ['Income [HKD 40,000](value:v', '40,000', 1],
  ])(
    'preserves pending authored quantities until canonical validation: %s',
    (markdown, amount, count) => {
      const item = (answer as unknown as AttributedAnswer).attribution.evidence[0]
      const { container } = render(
        <AttributedAnswerRenderer
          source={{
            kind: 'preview',
            itemId: 'placement',
            revealOrigin: 'immediate',
            markdown,
            liveEvidence: [
              {
                model_ref: 'v1',
                item,
                handle: {
                  alias: `e_${'a'.repeat(20)}`,
                  evidence_id: item.evidence_id,
                  display_value: item.display_value,
                },
              },
            ],
          }}
        />
      )
      const text = container.querySelector('article')?.textContent ?? ''
      expect(text.split(amount).length - 1).toBe(count)
      expect(text).not.toContain('value:')
      if (markdown.includes('value:v999')) {
        expect(container.querySelector('[data-evidence-id]')).toBeNull()
        expect(text).not.toContain('40,000')
      }
      for (const value of container.querySelectorAll('[data-evidence-id]')) {
        expect(value).toHaveAttribute('data-claim-status', 'pending')
      }
    }
  )

  it('can initially open the production evidence inspector for an embedded demo', () => {
    render(
      <AttributedAnswerRenderer
        source={canonicalSource(answer)}
        initialOpenEvidenceId="ev_run-1_cash"
      />
    )

    expect(screen.getByRole('dialog', { name: 'Evidence for Available cash' })).toHaveTextContent(
      'HKD 40,000'
    )
  })

  it('replaces pending reference display with canonical failure status without retaining confidence', () => {
    const item = (answer as unknown as AttributedAnswer).attribution.evidence[0]
    const { container, rerender } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: 'pending-label',
          revealOrigin: 'immediate',
          markdown: 'Income [HKD 99](value:v1).',
          liveEvidence: [
            {
              model_ref: 'v1',
              item,
              handle: {
                alias: `e_${'a'.repeat(20)}`,
                evidence_id: item.evidence_id,
                display_value: item.display_value,
              },
            },
          ],
        }}
      />
    )
    expect(container.querySelector('[data-evidence-id]')).toHaveAttribute(
      'data-claim-status',
      'pending'
    )
    expect(screen.queryByLabelText('Confidence: 100%')).not.toBeInTheDocument()

    const flagged = structuredClone(answer)
    flagged.attribution.assessments[0] = {
      ...flagged.attribution.assessments[0],
      status: 'unsupported',
      confidence: 0,
      reason_codes: ['VALUE_LABEL_MISMATCH'],
    }
    rerender(<AttributedAnswerRenderer source={canonicalSource(flagged)} />)
    expect(container.querySelector('[data-claim-status="pending"]')).toBeNull()
    expect(container.querySelector('[data-evidence-id="ev_run-1_cash"]')).toHaveAttribute(
      'data-claim-status',
      'unsupported'
    )
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Available cash' }))
    expect(screen.getByLabelText('Confidence: 0%')).toBeInTheDocument()
    expect(screen.queryByLabelText('Confidence: 100%')).not.toBeInTheDocument()
  })

  it('renders the typed tree and opens the exact evidence inspector without a markdown pass', () => {
    render(<AttributedAnswerRenderer source={canonicalSource(answer)} />)

    expect(screen.getByRole('heading', { name: 'Cash runway' })).toBeInTheDocument()
    expect(screen.getByRole('strong')).toHaveTextContent('HKD 40,000')
    expect(screen.getByText('Keep six months liquid.')).toBeInTheDocument()

    const valueTrigger = screen.getByRole('button', {
      name: 'Inspect evidence for Available cash',
    })
    expect(valueTrigger).toHaveClass('underline', 'decoration-dotted', 'underline-offset-2')
    expect(valueTrigger.querySelector('[data-evidence-id]')).toHaveTextContent('HKD 40,000')
    fireEvent.click(valueTrigger)
    const valueDialog = screen.getByRole('dialog', { name: 'Evidence for Available cash' })
    expect(valueDialog).toHaveTextContent('Available cash')
    expect(valueDialog).toHaveTextContent('HKD 40,000')
    expect(valueDialog).not.toHaveTextContent('accounts.available_cash')
    expect(valueDialog).not.toHaveTextContent('ledger_accounts_read')
    expect(within(valueDialog).getByText('HKD 40,000')).toBeInTheDocument()
    expect(within(valueDialog).getByRole('button', { name: /Available cash/ })).not.toHaveAttribute(
      'title'
    )

    const sentenceTrigger = screen.getByRole('button', { name: 'Inspect 2 evidence items' })
    expect(sentenceTrigger).toHaveTextContent('2')
    expect(sentenceTrigger.querySelector('sup')).toHaveClass('ml-0', 'mr-[3px]')
    fireEvent.click(sentenceTrigger)
    expect(screen.getByRole('dialog', { name: 'Evidence for this sentence' })).toHaveTextContent(
      'Monthly expense'
    )
  })

  it('shows every source owned by a joint numeric mention without duplicating the value', () => {
    const joint = structuredClone(answer)
    joint.attribution.evidence[1] = {
      ...joint.attribution.evidence[0],
      evidence_id: 'ev_run-1_expense',
      label: 'Second account balance',
      source_span_ids: ['es_expense'],
    }
    joint.attribution.edges[0].bindings[1].value_mention_ids = ['m_value']
    joint.attribution.edges[0].bindings[1].role = 'premise'
    const { container } = render(<AttributedAnswerRenderer source={canonicalSource(joint)} />)
    expect(container.querySelectorAll('[data-evidence-id]')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Available cash' }))
    const dialog = screen.getByRole('dialog', { name: 'Evidence for Available cash' })
    expect(dialog).toHaveTextContent('Available cash')
    expect(dialog).toHaveTextContent('Second account balance')
    expect(within(dialog).getAllByText('HKD 40,000')).toHaveLength(2)
  })

  it('shimmers every cited numeric value while post-hoc verification is running', () => {
    const { container } = render(
      <AttributedAnswerRenderer source={canonicalSource(answer)} postHocVerificationPending />
    )

    const article = container.querySelector('[data-posthoc-verification="running"]')
    const value = container.querySelector('[data-evidence-id="ev_run-1_cash"]')
    expect(article).toHaveAttribute('aria-busy', 'true')
    expect(value).toHaveAttribute('data-posthoc-verifying', 'true')
    expect(value?.querySelector('[data-verification-wave="running"]')).toHaveAccessibleName(
      'HKD 40,000'
    )
  })

  it('shimmers rendered numeric evidence without a terminal citation group', () => {
    const structuredNumericAnswer = structuredClone(answer)
    structuredNumericAnswer.attribution.citation_groups = []
    structuredNumericAnswer.attribution.sentence_spans = []
    const claimBlock = structuredNumericAnswer.document.blocks[1]
    if (claimBlock?.type !== 'paragraph') throw new Error('fixture contract')
    claimBlock.inlines = claimBlock.inlines.filter((inline) => inline.type !== 'terminal_citation')

    const { container } = render(
      <AttributedAnswerRenderer
        source={canonicalSource(structuredNumericAnswer)}
        postHocVerificationPending
      />
    )

    const value = container.querySelector('[data-evidence-id="ev_run-1_cash"]')
    expect(value).toHaveAttribute('data-posthoc-verifying', 'true')
    expect(value?.querySelector('[data-verification-wave="running"]')).toHaveAccessibleName(
      'HKD 40,000'
    )
  })

  it('replaces confidence bars with the verification shield after post-hoc checking', () => {
    render(
      <AttributedAnswerRenderer
        source={canonicalSource(answer)}
        postHocVerification={postHocVerification}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Available cash' }))

    expect(screen.getByLabelText('Verified confidence: 100%')).toHaveAttribute(
      'data-posthoc-confidence',
      'checked'
    )
  })

  it.each([1, 0])(
    'shows claim confidence %s when the ledger source has no confidence',
    (confidence) => {
      const ledgerAnswer = structuredClone(answer)
      ledgerAnswer.attribution.evidence[0].confidence = null
      ledgerAnswer.attribution.assessments[0].confidence = confidence
      ledgerAnswer.attribution.assessments[0].reason_codes =
        confidence === 0 ? ['VALUE_BINDINGS_CHECKED', 'SEMANTIC_CHECK_PENDING'] : []

      render(<AttributedAnswerRenderer source={canonicalSource(ledgerAnswer)} />)
      fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Available cash' }))

      expect(screen.getByLabelText(`Confidence: ${confidence * 100}%`)).toBeInTheDocument()
      expect(screen.queryByLabelText('Source confidence not provided')).not.toBeInTheDocument()
      if (confidence === 0) {
        expect(
          screen.getByTitle('Generated confidence: 0%. Interpretation has not been checked.')
        ).toBeInTheDocument()
      }
    }
  )

  it('scopes the indicator to the selected claim when another claim uses the same evidence', () => {
    const sharedEvidenceAnswer = structuredClone(answer)
    sharedEvidenceAnswer.attribution.evidence[0].confidence = null
    sharedEvidenceAnswer.attribution.claims.push({
      ...sharedEvidenceAnswer.attribution.claims[0],
      claim_id: 'cl_interpretation',
      ordinal: 1,
    })
    sharedEvidenceAnswer.attribution.edges.push({
      ...sharedEvidenceAnswer.attribution.edges[0],
      edge_id: 'edge_interpretation',
      claim_id: 'cl_interpretation',
      confidence: 0,
      bindings: sharedEvidenceAnswer.attribution.edges[0].bindings.map((binding) => ({
        ...binding,
        value_mention_ids: [],
      })),
    })
    sharedEvidenceAnswer.attribution.assessments.push({
      ...sharedEvidenceAnswer.attribution.assessments[0],
      assessment_id: 'assessment_interpretation',
      claim_id: 'cl_interpretation',
      edge_ids: ['edge_interpretation'],
      confidence: 0,
      reason_codes: ['VALUE_BINDINGS_CHECKED', 'SEMANTIC_CHECK_PENDING'],
    })

    render(<AttributedAnswerRenderer source={canonicalSource(sharedEvidenceAnswer)} />)
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Available cash' }))

    expect(screen.getByLabelText('Confidence: 100%')).toBeInTheDocument()
    expect(screen.queryByLabelText('Confidence: 0%')).not.toBeInTheDocument()
  })

  it('keeps failed post-hoc evidence out of the verified number state', () => {
    const failedVerification = structuredClone(postHocVerification)
    failedVerification.status = 'failed'
    failedVerification.verifiedConfidence = 0
    failedVerification.evidence[0].status = 'failed'
    failedVerification.evidence[0].verifiedConfidence = 0

    const { container } = render(
      <AttributedAnswerRenderer
        source={canonicalSource(answer)}
        postHocVerification={failedVerification}
      />
    )

    const value = container.querySelector('[data-evidence-id="ev_run-1_cash"]')
    expect(value).toHaveAttribute('data-posthoc-checked', 'true')
    expect(value?.closest('button')).not.toHaveClass('text-amber-600')
  })

  it('opens transaction snapshot properties in a Vestry Selection L2 panel', () => {
    const transactionAnswer = structuredClone(answer)
    transactionAnswer.attribution.evidence[0].metadata = {
      transaction_id: 'tx-1',
      transaction_description: 'Coffee with Michelle',
      transaction_type: 'expense',
      transaction_date: '2026-07-12',
      account_id: 'acct-1',
      account_name: 'HSBC One',
      category: 'Dining',
    }

    render(<AttributedAnswerRenderer source={canonicalSource(transactionAnswer)} />)
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Available cash' }))

    const dialog = screen.getByRole('dialog', { name: 'Evidence for Available cash' })
    expect(within(dialog).queryByText('expense')).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Coffee with Michelle'))

    const details = screen.getByLabelText('Transaction details for Coffee with Michelle')
    expect(details).toHaveClass('pt-1', 'pb-1')
    expect(details).not.toHaveClass('pt-3', 'pb-2')
    expect(within(details).queryByRole('heading', { name: 'Coffee with Michelle' })).toBeNull()
    expect(within(details).queryByText('Properties')).not.toBeInTheDocument()
    expect(within(details).queryByText('Transaction')).not.toBeInTheDocument()
    expect(details).toHaveTextContent('Jul 12, 2026')
    expect(details).toHaveTextContent('HSBC One')
    expect(details).toHaveTextContent('Expense')
    expect(details).toHaveTextContent('Dining')
    expect(within(details).queryByRole('heading', { name: 'Category' })).toBeNull()
    expect(screen.getByTestId('citation-transaction-category').closest('dl')).not.toBeNull()
    const accountPill = within(details).getByRole('button', { name: 'Account HSBC One' })
    expect(accountPill).toHaveAttribute('data-account-mention-id', 'acct-1')
    expect(accountPill.querySelector('[data-card-thumbnail]')).not.toBeNull()
    for (const pill of [
      screen.getByTestId('citation-transaction-type'),
      screen.getByTestId('citation-transaction-category'),
    ]) {
      expect(pill).toHaveClass('h-5', 'gap-1', 'px-2', 'text-[11px]')
    }
  })

  it('opens account snapshot properties in the same compact L2 language', () => {
    const accountAnswer = structuredClone(answer)
    accountAnswer.attribution.evidence[0].label = 'HSBC Signature account balance'
    accountAnswer.attribution.evidence[0].metadata = {
      entity_type: 'account',
      source_record_key: 'acct-hsbc',
      account_id: 'acct-hsbc',
      account_name: 'HSBC Signature',
      account_type: 'credit_card',
      card_network: 'visa',
      card_last4: '1234',
      currency: 'HKD',
      last_activity_date: '2026-07-20',
    }

    render(<AttributedAnswerRenderer source={canonicalSource(accountAnswer)} />)
    fireEvent.click(
      screen.getByRole('button', { name: 'Inspect evidence for HSBC Signature account balance' })
    )
    fireEvent.click(screen.getByText('HSBC Signature account balance'))

    const details = screen.getByLabelText('Account details for HSBC Signature account balance')
    expect(details).toHaveClass('pt-1', 'pb-1')
    expect(details).toHaveTextContent('Balance')
    expect(details).toHaveTextContent('AccountHSBC Signature•••• 1234')
    expect(within(details).getByRole('button', { name: 'Account HSBC Signature' })).toHaveAttribute('data-account-mention-id', 'acct-hsbc')
    expect(details.querySelector('[data-card-thumbnail]')).not.toBeNull()
    expect(details).toHaveTextContent('TypeCredit card')
    expect(details).toHaveTextContent('Last activityJul 20, 2026')
    expect(details).toHaveTextContent('CurrencyHKD')
    expect(within(details).queryByText('Properties')).not.toBeInTheDocument()
  })

  it('shows finalized statement due metadata without relabeling forecasts', () => {
    const statementAnswer = structuredClone(answer)
    statementAnswer.attribution.evidence[0].label = 'Amex Platinum card amount due'
    statementAnswer.attribution.evidence[0].source = 'calc'
    statementAnswer.attribution.evidence[0].metadata = {
      entity_type: 'statement',
      source_record_key: 'stmt-1',
      statement_id: 'stmt-1',
      account_id: 'acct-amex',
      account_name: 'Amex Platinum',
      amount_kind: 'settlement_remaining_due',
      due_date: '2026-07-10',
      closing_date: '2026-06-18',
      statement_balance: 920,
      minimum_payment_due: 230,
      settled_amount: 250,
      status: 'overdue',
      calculation_method: 'Finalized statement remaining due',
    }
    statementAnswer.attribution.evidence[0].presentation = {
      value: '40,000.00 HKD',
      amounts: {
        statement_balance: '920.00 HKD',
        minimum_payment_due: '230.00 HKD',
        settled_amount: '250.00 HKD',
      },
    }

    render(<AttributedAnswerRenderer source={canonicalSource(statementAnswer)} />)
    fireEvent.click(
      screen.getByRole('button', { name: 'Inspect evidence for Amex Platinum card amount due' })
    )
    fireEvent.click(screen.getByText('Amex Platinum card amount due'))

    const details = screen.getByLabelText('Statement details for Amex Platinum card amount due')
    expect(details).toHaveTextContent('Remaining due')
    expect(details).toHaveTextContent('Due dateJul 10, 2026')
    expect(details).toHaveTextContent('Closing dateJun 18, 2026')
    expect(details).toHaveTextContent('920.00')
    expect(details).toHaveTextContent('230.00')
    expect(details).toHaveTextContent('250.00')
    expect(details).toHaveTextContent('AccountAmex Platinum')
    expect(details).toHaveTextContent('StatusOverdue')
    expect(details).toHaveTextContent('Finalized statement remaining due')
    expect(details).not.toHaveTextContent('Projected due')
  })

  it('labels open-cycle statement charges as new charges rather than remaining due', () => {
    const statementAnswer = structuredClone(answer)
    statementAnswer.attribution.evidence[0].label = 'Amex Platinum new charges'
    statementAnswer.attribution.evidence[0].metadata = {
      entity_type: 'statement',
      account_id: 'acct-amex',
      account_name: 'Amex Platinum',
      amount_kind: 'open_cycle_new_charges',
      due_date: '2026-08-10',
    }

    render(<AttributedAnswerRenderer source={canonicalSource(statementAnswer)} />)
    fireEvent.click(
      screen.getByRole('button', { name: 'Inspect evidence for Amex Platinum new charges' })
    )
    fireEvent.click(screen.getByText('Amex Platinum new charges'))

    const details = screen.getByLabelText('Statement details for Amex Platinum new charges')
    expect(details).toHaveTextContent('New charges')
    expect(details).toHaveTextContent('Projected dueAug 10, 2026')
    expect(details).not.toHaveTextContent('Remaining due')
  })

  it('opens typed subscription properties from the captured obligation snapshot', () => {
    const subscriptionAnswer = structuredClone(answer)
    subscriptionAnswer.attribution.evidence[0].label = 'Spotify Premium due'
    subscriptionAnswer.attribution.evidence[0].metadata = {
      entity_type: 'subscription',
      source_type: 'subscription',
      source_id: 'sub-spotify',
      occurrence_key: 'subscription:sub-spotify:revision-1:2026-08-10',
      due_date: '2026-08-10',
      account_name: 'WeChat Pay',
      frequency: 'monthly',
      schedule: {
        revision_id: 'revision-1',
        frequency: 'monthly',
        effective_from: '2026-08-10',
        effective_until: null,
        timezone: 'Asia/Hong_Kong',
      },
      category_id: 'category-private-id',
      category: 'App subscriptions / Media',
      category_name: 'Media',
      category_path: 'App subscriptions / Media',
      tags: ['fixed_expense'],
      auto_post: true,
      active: true,
      status: 'upcoming',
      source_status: 'active',
      source_url: 'https://spotify.example/account',
    }

    render(<AttributedAnswerRenderer source={canonicalSource(subscriptionAnswer)} />)
    fireEvent.click(
      screen.getByRole('button', { name: 'Inspect evidence for Spotify Premium due' })
    )
    fireEvent.click(screen.getByText('Spotify Premium due'))

    const details = screen.getByLabelText('Subscription details for Spotify Premium due')
    expect(details).toHaveTextContent('40,000')
    expect(details).toHaveTextContent('Aug 10, 2026')
    expect(details).toHaveTextContent('WeChat Pay')
    expect(details).toHaveTextContent('Monthly')
    expect(details).toHaveTextContent('App subscriptions / Media')
    expect(details).toHaveTextContent('Fixed expense')
    expect(details).toHaveTextContent('Payment statusUpcoming')
    expect(details).toHaveTextContent('Source statusActive')
    expect(details).toHaveTextContent('Automatic')
    expect(details).toHaveTextContent('spotify.example/account')
    expect(details).not.toHaveTextContent('category-private-id')
  })

  it('opens an upcoming summary as a calculation instead of a subscription entity', () => {
    const summaryAnswer = structuredClone(answer)
    summaryAnswer.attribution.evidence[0].kind = 'calculation'
    summaryAnswer.attribution.evidence[0].label = 'Upcoming subscription total (HKD)'
    summaryAnswer.attribution.evidence[0].metadata = {
      entity_type: 'payment_obligation_summary',
      source_type: 'subscription',
      group: 'upcoming_payments_summary',
      as_of: '2026-07-22',
      horizon_date: '2026-08-21',
    }
    summaryAnswer.attribution.formulas = [
      {
        kind: 'decimal_expression',
        formula_id: 'formula_upcoming_subscription_total',
        output_evidence_id: 'ev_run-1_cash',
        input_evidence_ids: ['ev_run-1_expense'],
        expression: 'x0',
        evaluator_version: 'decimal-expression-v1',
        precision: 34,
        rounding_mode: 'ROUND_HALF_EVEN',
      },
    ]

    render(<AttributedAnswerRenderer source={canonicalSource(summaryAnswer)} />)
    fireEvent.click(
      screen.getByRole('button', {
        name: 'Inspect evidence for Upcoming subscription total (HKD)',
      })
    )
    fireEvent.click(screen.getByText('Upcoming subscription total'))

    const details = screen.getByLabelText('Evidence details for Upcoming subscription total (HKD)')
    expect(details).toHaveTextContent('Expression')
    expect(details).toHaveTextContent('x0')
    expect(details).toHaveTextContent('Inputs')
    expect(details).toHaveTextContent('Monthly expense')
    expect(details).not.toHaveTextContent('Cadence')
  })

  it('turns category calculation metadata into human-readable property rows', () => {
    const categoryAnswer = structuredClone(answer)
    categoryAnswer.attribution.evidence[0].source = 'quant'
    categoryAnswer.attribution.evidence[0].label = 'Expense: Dining'
    categoryAnswer.attribution.evidence[0].metadata = {
      metric_type: 'expense_category',
      category: 'Dining',
      calculation_method:
        'period=last_6_complete_months; category_type=variable_observed; active_months=6; zero_months=0',
    }

    render(<AttributedAnswerRenderer source={canonicalSource(categoryAnswer)} />)
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Dining' }))

    expect(screen.queryByText('Expense: Dining')).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Dining'))

    const details = screen.getByLabelText('Evidence details for Dining')
    expect(within(details).queryByRole('heading', { name: 'Dining' })).toBeNull()
    expect(details).not.toHaveTextContent('Expense:')
    expect(details).not.toHaveTextContent('last_6_complete_months')
    expect(details).not.toHaveTextContent('variable_observed')
    expect(details).toHaveTextContent('PeriodLast 6 complete months')
    expect(details).toHaveTextContent('Category behaviorVariable spending')
    expect(details).toHaveTextContent('Months with spending6')
    expect(details).toHaveTextContent('Months with no spending0')
    expect(within(details).queryByText('Method')).not.toBeInTheDocument()
    expect(screen.getByTestId('citation-aggregate-category')).toHaveClass(
      'h-5',
      'gap-1',
      'px-2',
      'text-[11px]'
    )

    const propertyIcons = Array.from(details.querySelectorAll('[data-evidence-property-icon]'))
    expect(propertyIcons.map((icon) => icon.getAttribute('data-evidence-property-icon'))).toEqual([
      'category_type',
      'active_months',
      'zero_months',
    ])
    const evidenceDetails = details.querySelector('[data-evidence-details]')
    expect(evidenceDetails).toHaveClass('[&_[data-detail-property-row]]:py-1.5')
    expect(evidenceDetails).not.toHaveClass(
      '[&_[data-detail-property-icon]]:mt-px',
      '[&_[data-detail-property-row]]:items-start'
    )
    for (const icon of propertyIcons) {
      expect(icon.closest('[data-detail-property-row]')).toHaveClass('items-center')
      expect(icon.closest('[data-detail-property-icon]')).toBeInTheDocument()
    }
  })

  it('presents budget averages as category plus a muted period', () => {
    const budgetAverageAnswer = structuredClone(answer)
    budgetAverageAnswer.attribution.evidence[0].source = 'quant'
    budgetAverageAnswer.attribution.evidence[0].label = 'Budget Avg: Software'
    budgetAverageAnswer.attribution.evidence[0].metadata = {
      group: 'budget_category',
      raw_fields: ['Software'],
      calculation_method:
        'period=last_6_complete_months; category_type=variable_observed; active_months=6; zero_months=0',
    }

    render(<AttributedAnswerRenderer source={canonicalSource(budgetAverageAnswer)} />)
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Software' }))

    const dialog = screen.getByRole('dialog', { name: 'Evidence for Software' })
    expect(within(dialog).getByText('Software')).toHaveClass('text-foreground')
    expect(within(dialog).getByText('Last 6 complete months')).toHaveClass('text-subtle')
    expect(within(dialog).queryByText('Budget Avg: Software')).toBeNull()
  })

  it('opens L2 for legacy cash-flow and monthly budget evidence groups', () => {
    const legacyAggregateAnswer = structuredClone(answer)
    legacyAggregateAnswer.attribution.evidence[0].label = 'Avg Monthly Income'
    legacyAggregateAnswer.attribution.evidence[0].source = 'quant'
    legacyAggregateAnswer.attribution.evidence[0].metadata = { group: 'cashflow' }

    const { unmount } = render(
      <AttributedAnswerRenderer source={canonicalSource(legacyAggregateAnswer)} />
    )
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Avg Monthly Income' }))
    fireEvent.click(screen.getByText('Avg Monthly Income'))
    expect(screen.getByLabelText('Evidence details for Avg Monthly Income')).toHaveTextContent(
      'Value'
    )
    unmount()

    const budgetMonthlyAnswer = structuredClone(answer)
    budgetMonthlyAnswer.attribution.evidence[0].label = 'Budget Monthly: Groceries 2026-06'
    budgetMonthlyAnswer.attribution.evidence[0].source = 'quant'
    budgetMonthlyAnswer.attribution.evidence[0].metadata = {
      group: 'budget_category_monthly',
      raw_fields: ['Groceries', '2026-06'],
    }

    render(<AttributedAnswerRenderer source={canonicalSource(budgetMonthlyAnswer)} />)
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Groceries' }))
    fireEvent.click(screen.getByText('Groceries'))
    const details = screen.getByLabelText('Evidence details for Groceries')
    expect(details).toHaveTextContent('Period2026-06')
    expect(details).toHaveTextContent('CategoryGroceries')
  })

  it.each([null, undefined])('still rejects unresolved proposal references returning %s', (result) => {
    const unresolved = structuredClone(answer)
    unresolved.document.blocks.unshift({
      type: 'proposal_ref',
      block_id: 'unresolved-proposal',
      group_id: 'missing-group',
    })
    expect(() => render(
      <AttributedAnswerRenderer source={canonicalSource(unresolved)} renderProposalRef={() => result} />
    )).toThrow('Unknown proposal group "missing-group"')
  })

  it('rejects missing evidence when preparing the external canonical fixture', () => {
    const invalid = structuredClone(answer)
    const paragraph = invalid.document.blocks[1]
    if (paragraph?.type !== 'paragraph') throw new Error('fixture contract')
    const value = paragraph.inlines[1]
    if (value?.type !== 'evidence_value') throw new Error('fixture contract')
    value.evidence_id = 'ev_missing'

    expect(() => render(<AttributedAnswerRenderer source={canonicalSource(invalid)} />)).toThrow(
      ZodError
    )
  })

  it('delivers flagged claims with the shared confidence signal instead of hiding the answer', () => {
    const flagged = structuredClone(answer)
    flagged.attribution.assessments[0] = {
      ...flagged.attribution.assessments[0],
      status: 'unsupported',
      confidence: 0,
      reason_codes: ['BARE_QUANTITY'],
    }
    flagged.attribution.issues = [
      {
        code: 'BARE_QUANTITY',
        severity: 'warning',
        message: 'The exact quantity has no bound evidence marker.',
        claim_id: 'cl_cash',
        evidence_id: null,
        mention_id: null,
        span_id: null,
      },
    ]

    render(<AttributedAnswerRenderer source={canonicalSource(flagged)} />)

    expect(screen.getByRole('heading', { name: 'Cash runway' })).toBeInTheDocument()
    expect(screen.queryByText('Some claims may not be fully verified')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Available cash' }))
    const dialog = screen.getByRole('dialog', { name: 'Evidence for Available cash' })
    expect(screen.getByLabelText('Confidence: 0%')).toBeInTheDocument()
    expect(dialog).not.toHaveTextContent('0%')
    expect(dialog).toHaveTextContent('Available cash is HKD 40,000.')
    expect(dialog).not.toHaveTextContent('May not be fully verified')
  })

  it('renders every structured block and inline family recursively', () => {
    const complete = structuredClone(answer)
    complete.document.blocks.push(
      {
        type: 'paragraph',
        block_id: 'b_rich_inline',
        inlines: [
          {
            type: 'link',
            node_id: 'n_link',
            href: '/accounts',
            text: 'Accounts',
            title: 'Open accounts',
            marks: ['emphasis'],
          },
          { type: 'soft_break', node_id: 'n_soft_break' },
          { type: 'inline_math', node_id: 'n_inline_math', value: 'a^2+b^2=c^2' },
          { type: 'hard_break', node_id: 'n_hard_break' },
          {
            type: 'text',
            node_id: 'n_struck_code',
            text: 'reviewed',
            marks: ['strikethrough', 'code'],
          },
        ],
      },
      {
        type: 'notice',
        block_id: 'b_notice',
        tone: 'warning',
        inlines: [{ type: 'text', node_id: 'n_notice', text: 'Review liquidity.', marks: [] }],
      },
      {
        type: 'table',
        block_id: 'b_table',
        header: [
          {
            cell_id: 'cell_header',
            inlines: [{ type: 'text', node_id: 'n_header', text: 'Scenario', marks: [] }],
          },
        ],
        rows: [
          [
            {
              cell_id: 'cell_value',
              inlines: [{ type: 'text', node_id: 'n_cell', text: 'Base', marks: [] }],
            },
          ],
        ],
      },
      { type: 'code_block', block_id: 'b_code', value: 'cash - spend', language: 'text' },
      { type: 'math_block', block_id: 'b_math', value: '\\frac{40000}{8000}=5' },
      { type: 'thematic_break', block_id: 'b_rule' },
      { type: 'artifact_ref', block_id: 'b_artifact', artifact_id: 'artifact_1' },
      { type: 'proposal_ref', block_id: 'b_proposal', group_id: 'group_1' },
      { type: 'proposal_ref', block_id: 'b_grouped_proposal', group_id: 'group_2' }
    )

    render(
      <AttributedAnswerRenderer
        source={canonicalSource(complete)}
        artifacts={[
          {
            schema_version: 2,
            artifact_id: 'artifact_1',
            kind: 'text',
            name: 'Liquidity note',
            mime: 'text/plain',
            sha256: 'e6d83d750774deeb9415623222a2b884dc605ab71a13c6610967c5f1179fb0d7',
            byte_length: 30,
            content: { kind: 'inline', data: 'Keep the reserve accessible.' },
            source_ids: [],
            evidence_ids: [],
            derivation_ids: [],
          },
        ]}
        renderProposalRef={(groupId) =>
          groupId === 'group_1' ? (
            <div>Approve reserve transfer</div>
          ) : groupId === 'group_2' ? (
            false
          ) : null
        }
      />
    )

    expect(screen.getByRole('link', { name: 'Accounts' })).toHaveAttribute('href', '/accounts')
    expect(screen.getByText('Review liquidity.')).toBeInTheDocument()
    expect(screen.getByRole('table')).toHaveTextContent('ScenarioBase')
    expect(screen.getByText('cash - spend')).toBeInTheDocument()
    expect(screen.getByText('Liquidity note')).toBeInTheDocument()
    expect(screen.getByText('Keep the reserve accessible.')).toBeInTheDocument()
    expect(screen.getByText('Approve reserve transfer')).toBeInTheDocument()
    expect(document.querySelector('[data-answer-proposal="group_2"]')).toBeNull()
    expect(document.querySelector('.katex')).not.toBeNull()
    expect(document.querySelector('hr')).not.toBeNull()
  })

  it('loads a stored artifact through the authenticated binary fetcher', async () => {
    customFetchBlobMock.mockResolvedValue(
      new Blob(['Stored analysis output.'], { type: 'text/plain' })
    )
    const complete = structuredClone(answer)
    complete.document.blocks.push({
      type: 'artifact_ref',
      block_id: 'b_stored_artifact',
      artifact_id: 'artifact_stored',
    })

    render(
      <AttributedAnswerRenderer
        source={canonicalSource(complete)}
        artifacts={[
          {
            schema_version: 2,
            artifact_id: 'artifact_stored',
            kind: 'text',
            name: 'analysis.txt',
            mime: 'text/plain',
            sha256: 'a'.repeat(64),
            byte_length: 23,
            content: {
              kind: 'stored',
              href: '/agents/sessions/session-1/analysis-artifacts/workspace-1/cell-1/artifact_stored',
            },
            source_ids: [],
            evidence_ids: [],
            derivation_ids: [],
          },
        ]}
      />
    )

    expect(await screen.findByText('Stored analysis output.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Download file' })).toHaveAttribute(
      'href',
      'blob:analysis-artifact'
    )
    expect(customFetchBlobMock).toHaveBeenCalledWith(
      '/agents/sessions/session-1/analysis-artifacts/workspace-1/cell-1/artifact_stored',
      { sha256: 'a'.repeat(64), byteLength: 23 },
      { method: 'GET', headers: { Accept: 'text/plain' } },
      expect.any(AbortSignal)
    )
  })

  it('reports stored artifact integrity failures without exposing a download URL', async () => {
    customFetchBlobMock.mockRejectedValue(new ArtifactIntegrityErrorMock('mismatch'))
    const complete = structuredClone(answer)
    complete.document.blocks.push({
      type: 'artifact_ref',
      block_id: 'b_tampered_artifact',
      artifact_id: 'artifact_tampered',
    })

    render(
      <AttributedAnswerRenderer
        source={canonicalSource(complete)}
        artifacts={[
          {
            schema_version: 2,
            artifact_id: 'artifact_tampered',
            kind: 'text',
            name: 'tampered.txt',
            mime: 'text/plain',
            sha256: 'a'.repeat(64),
            byte_length: 8,
            content: {
              kind: 'stored',
              href: '/agents/sessions/session-1/analysis-artifacts/workspace-1/cell-1/artifact_tampered',
            },
            source_ids: [],
            evidence_ids: [],
            derivation_ids: [],
          },
        ]}
      />
    )

    expect(await screen.findByText('Artifact integrity check failed.')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Download file' })).not.toBeInTheDocument()
    expect(createObjectURLMock).not.toHaveBeenCalled()
  })

  it('renders generic table artifacts with string columns and array rows', () => {
    const complete = structuredClone(answer)
    complete.document.blocks.push({
      type: 'artifact_ref',
      block_id: 'b_table_artifact',
      artifact_id: 'artifact_table',
    })

    render(
      <AttributedAnswerRenderer
        source={canonicalSource(complete)}
        artifacts={[
          {
            schema_version: 2,
            artifact_id: 'artifact_table',
            kind: 'table',
            name: 'runway.json',
            mime: 'application/json',
            sha256: 'a'.repeat(64),
            byte_length: 128,
            content: {
              kind: 'inline',
              data: {
                columns: ['metric', 'value'],
                rows: [['runway_months', 8.4]],
              },
            },
            source_ids: [],
            evidence_ids: [],
            derivation_ids: [],
          },
        ]}
      />
    )

    expect(screen.getByRole('columnheader', { name: 'metric' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'runway_months' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: '8.4' })).toBeInTheDocument()
  })
})


it.each(['cite:v20', 'javascript:alert(1)', 'data:text/html,unsafe'])(
  'keeps historical table content without navigation for %s',
  (href) => {
    const historical = structuredClone(answer) as unknown as AttributedAnswer
    historical.document.blocks.push({
      type: 'table', block_id: 'historical-source-table',
      header: [{ cell_id: 'source-header', inlines: [
        { type: 'text', node_id: 'source-header-text', text: 'Source', marks: [] },
      ] }],
      rows: [[{ cell_id: 'source-cell', inlines: [
        { type: 'link', node_id: 'historical-source-link', href, title: null,
          text: 'Ledger record', marks: [] },
      ] }]],
    })
    const view = render(<AttributedAnswerRenderer source={canonicalSource(historical)} />)
    expect(screen.getByText('Ledger record')).toBeInTheDocument()
    expect(view.container.querySelector(`a[href="${href}"]`)).toBeNull()
    expect(view.container.textContent).not.toContain(href)
    expect(screen.getByText('Cash runway')).toBeInTheDocument()
  }
)

it('reuses the validated canonical graph through terminal and reveals the same final DOM', async () => {
  vi.useFakeTimers()
  const source = { ...canonicalSource(answer), revealOrigin: 'live' as const }
  const parse = vi.spyOn(runtimeContracts, 'parseAttributedAnswer')
  const displaySpans = vi.spyOn(runtimeContracts, 'attributedAnswerDisplaySpans')
  const now = vi.spyOn(performance, 'now').mockReturnValue(0)
  const view = render(<AttributedAnswerRenderer source={source} />)
  const article = view.container.querySelector('article')!
  expect(article).toHaveTextContent('Cash runway')
  expect(article.textContent!.length).toBeLessThanOrEqual(12)
  await act(async () => vi.advanceTimersByTime(16))
  const partial = article.textContent!
  expect(partial.length).toBeGreaterThan(0)
  view.rerender(<AttributedAnswerRenderer source={{ ...source, revealOrigin: 'immediate' }} streamComplete />)
  expect(article.textContent).toBe(partial)
  expect(article).toHaveAttribute('aria-busy', 'true')
  now.mockReturnValue(2_000)
  await act(async () => vi.advanceTimersByTime(16))
  expect(article.textContent!.length - partial.length).toBeLessThanOrEqual(48)
  await finishPreviewReveal()
  expect(article).not.toHaveAttribute('aria-busy')
  expect(displaySpans).toHaveBeenCalledTimes(1)
  expect(parse).not.toHaveBeenCalled()
  // Radix allocates new DOM IDs on a real remount; keep every other attribute.
  const normalizeIds = (html: string) => html.replace(/radix-[^" ]+/g, 'radix-instance')
  const finalDom = normalizeIds(article.innerHTML)
  view.unmount()
  const history = render(<AttributedAnswerRenderer source={{ ...source, revealOrigin: 'immediate' }} streamComplete />)
  expect(normalizeIds(history.container.querySelector('article')!.innerHTML)).toBe(finalDom)
  expect(history.container.querySelector('article')).not.toHaveAttribute('aria-busy')
})


it('opens the captured web source from a citation pill in preview and final answers', () => {
  const data = structuredClone(answer) as unknown as AttributedAnswer
  const url = 'https://www.ird.gov.hk/eng/tax/drd.htm'
  for (const item of data.attribution.evidence) {
    item.source = 'web'
    item.metadata = { url, source_title: 'Domestic rents' }
  }
  const item = data.attribution.evidence[0]!
  const { rerender } = render(<AttributedAnswerRenderer source={{
    kind: 'preview', itemId: 'tax', revealOrigin: 'immediate',
    markdown: '合租和租期都会影响可扣除金额。[cite:v1]',
    liveEvidence: [{ model_ref: 'v1', item,
      handle: { alias: 'v1', evidence_id: item.evidence_id, display_value: item.display_value } }],
  }} />)
  expect(screen.getByRole('button', { name: 'Inspect 1 web sources' })).toHaveTextContent('ird.gov.hk')
  rerender(<AttributedAnswerRenderer source={canonicalSource(data)} />)
  const pill = screen.getByRole('button', { name: 'Inspect 1 web sources' })
  fireEvent.click(pill)
  expect(screen.getByRole('link', { name: /Domestic rents/ })).toHaveAttribute('href', url)
})

it('opens the exact cited image from live and saved answers', () => {
  const data = structuredClone(answer) as unknown as AttributedAnswer
  const attachment = { id: 'ticket', sourceId: 'attachment:ticket', name: 'Ticket.png',
    mediaType: 'image/png', byteLength: 10, sha256: 'a'.repeat(64), relativePath: 'uploads/ticket.png',
    contentHref: '/agents/sessions/session/attachments/ticket/content' }
  for (const item of data.attribution.evidence) {
    item.source = 'document'
    item.tool_name = 'image_input'
    item.metadata = { image_attachment: attachment, source_title: attachment.name }
  }
  const item = data.attribution.evidence[0]!
  const open = vi.fn(() => true)
  const view = (source: AttributedAnswerSource) => <ChatSourceLinkContext.Provider value={open}>
    <AttributedAnswerRenderer source={source} />
  </ChatSourceLinkContext.Provider>
  const { rerender } = render(view({ kind: 'preview', itemId: 'receipt', revealOrigin: 'immediate',
    markdown: '见票面。[cite:v1]', liveEvidence: [{ model_ref: 'v1', item,
      handle: { alias: 'v1', evidence_id: item.evidence_id, display_value: item.display_value } }]}))
  expect(screen.getByRole('button', { name: 'Inspect 1 source' })).toHaveTextContent('Ticket.png')
  rerender(view(canonicalSource(data)))
  fireEvent.click(screen.getByRole('button', { name: 'Inspect 1 source' }))
  fireEvent.click(screen.getByRole('link', { name: /Ticket.png/ }))
  expect(open).toHaveBeenCalledWith(attachment.contentHref, attachment)
})

describe('Gmail source citations', () => {
  const gmailAnswer = (source: 'document' | 'web' = 'document') => {
    const result = structuredClone(answer) as unknown as AttributedAnswer
    result.attribution.evidence.forEach((item) => {
      item.source = source
      item.tool_name = 'gmail_search_emails'
      item.label = 'Mailbox update'
      item.metadata = { plugin: 'gmail', url: 'https://mail.google.com/mail/u/0/#all/message-1', snippet_only: false }
      item.locator = item.evidence_id === 'ev_run-1_expense'
        ? 'messages.0.payload.body.content' : 'messages.0.payload.headers.0.value'
      if (item.evidence_id === 'ev_run-1_expense') item.display_value = '<html><head><style>.mail { color: red }</style></head><body><p>Automatic security patches.</p><p>Redeploy after credential rotation.</p></body></html>'
    })
    result.attribution.sources[0].title = 'gmail_batch_read_email'
    const block = result.document.blocks[1]
    if (block.type !== 'paragraph') throw new Error('Expected paragraph')
    block.inlines.splice(block.inlines.length - 1, 0, {
      type: 'link', node_id: 'mail-link', href: 'https://mail.google.com/mail/u/0/#all/message-1',
      text: '查看邮件', title: null, marks: [],
    })
    return result
  }

  it('uses one pill for the linked email and its citation, deduplicating fields of the same message', () => {
    const images: HTMLImageElement[] = []
    const imageConstructor = vi.spyOn(window, 'Image').mockImplementation(function () {
      const image = document.createElement('img')
      images.push(image)
      return image
    })
    try {
      const data = gmailAnswer()
      const { container } = render(<AttributedAnswerRenderer source={canonicalSource(data)} />)
      act(() => {
        for (const image of images) image.dispatchEvent(new Event('load'))
      })
      const pill = screen.getByRole('button', { name: 'Inspect 1 plugin sources' })
      expect(pill).toHaveTextContent('Gmail')
      expect(container.querySelector('sup')).toBeNull()
      expect(screen.queryByText('查看邮件')).not.toBeInTheDocument()
      expect(pill.querySelector('img')?.getAttribute('src')).toContain('gmail.png')
      fireEvent.click(pill)
      expect(screen.getByRole('link', { name: /Mailbox update/ })).toHaveAttribute('href', 'https://mail.google.com/mail/u/0/#all/message-1')
      const preview = screen.getByText('Automatic security patches. Redeploy after credential rotation.')
      expect(preview).toBeInTheDocument()
      expect(preview).toHaveClass('line-clamp-3', 'whitespace-normal')
      expect(preview).not.toHaveClass('max-h-[51px]')
      expect(screen.queryByText('gmail_batch_read_email')).not.toBeInTheDocument()
      expect(screen.queryByText('.mail { color: red }')).not.toBeInTheDocument()
      expect(data.attribution.evidence.every((item) => item.source === 'document')).toBe(true)
    } finally {
      imageConstructor.mockRestore()
    }
  })

  it('keeps paragraph breaks from creating a separate ellipsis line in the preview', () => {
    const data = gmailAnswer()
    data.attribution.evidence[1].display_value = 'First paragraph.\n\nSecond paragraph.\n\n'
    render(<AttributedAnswerRenderer source={canonicalSource(data)} />)
    fireEvent.click(screen.getByRole('button', { name: 'Inspect 1 plugin sources' }))
    const preview = screen.getByText('First paragraph. Second paragraph.')
    expect(preview.textContent).toBe('First paragraph. Second paragraph.')
    expect(preview).toHaveClass('line-clamp-3', 'whitespace-normal')
    expect(data.attribution.evidence[1].display_value).toContain('\n\n')
  })

  it('retains an unrelated mail link instead of folding it into another message citation', () => {
    const data = gmailAnswer()
    const block = data.document.blocks[1]
    if (block.type !== 'paragraph') throw new Error('Expected paragraph')
    const link = block.inlines.find((inline) => inline.type === 'link')
    if (link?.type !== 'link') throw new Error('Expected link')
    link.href = 'https://mail.google.com/mail/u/0/#all/other-message'
    render(<AttributedAnswerRenderer source={canonicalSource(data)} />)
    expect(screen.getByRole('link', { name: '查看邮件' })).toHaveAttribute('href', link.href)
    expect(screen.getByRole('button', { name: 'Inspect 1 plugin sources' })).toBeInTheDocument()
  })
})
