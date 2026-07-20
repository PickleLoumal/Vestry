import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { ProtocolViolation } from '@/shared/api/attribution'

import { AttributedAnswerRenderer } from './AttributedAnswerRenderer'

const HASH = 'a'.repeat(64)

const answer = {
  document: {
    schema_version: 1,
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
            type: 'citation',
            node_id: 'n_citation',
            mention_id: 'm_citation',
            evidence_ids: ['ev_run-1_cash', 'ev_run-1_expense'],
            claim_id: 'cl_cash',
            edge_id: 'edge_cash',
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
    schema_version: 1,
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
        fingerprint: HASH,
        source_span_ids: ['es_cash'],
        metadata: {},
      },
      {
        evidence_id: 'ev_run-1_expense',
        origin_run_id: 'run-1',
        origin_call_id: 'call_expense',
        tool_name: 'quant_get_expenses',
        source: 'quant',
        kind: 'fact',
        label: 'Monthly expense',
        display_value: 'HKD 8,000',
        quantity: null,
        source_revision: 'ledger:42',
        locator: 'expenses.monthly',
        captured_at: '2026-07-20T10:00:00Z',
        confidence: 1,
        fingerprint: HASH,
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
        value_hash: HASH,
      },
      {
        kind: 'structured',
        span_id: 'es_expense',
        source_id: 'src_ledger',
        source_revision: 'ledger:42',
        locator: 'expenses.monthly',
        record_key: 'expense',
        value_hash: HASH,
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
        start: { block_id: 'b_claim', leaf_id: 'n_prefix', utf8_offset: 0, affinity: 'before' },
        end: { block_id: 'b_claim', leaf_id: 'n_suffix', utf8_offset: 1, affinity: 'after' },
        quote: 'Available cash is HKD 40,000.',
        quote_hash: HASH,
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
            mention_ids: ['m_value', 'm_citation'],
            evidence_span_ids: ['es_cash'],
            role: 'premise',
            necessity: 'necessary',
          },
          {
            evidence_id: 'ev_run-1_expense',
            mention_ids: ['m_citation'],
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

describe('AttributedAnswerRenderer', () => {
  it('renders the typed tree and opens the exact evidence inspector without a markdown pass', () => {
    render(<AttributedAnswerRenderer answer={answer} />)

    expect(screen.getByRole('heading', { name: 'Cash runway' })).toBeInTheDocument()
    expect(screen.getByRole('strong')).toHaveTextContent('HKD 40,000')
    expect(screen.getByText('Keep six months liquid.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Available cash' }))
    expect(screen.getByRole('dialog', { name: 'Evidence for Available cash' })).toHaveTextContent(
      'accounts.available_cash'
    )

    fireEvent.click(screen.getByRole('button', { name: 'Inspect 2 sources' }))
    expect(screen.getByRole('dialog', { name: 'Evidence for this claim' })).toHaveTextContent(
      'Monthly expense'
    )
  })

  it('fails closed when an inline mention references evidence outside the attribution graph', () => {
    const invalid = structuredClone(answer)
    const paragraph = invalid.document.blocks[1]
    if (paragraph?.type !== 'paragraph') throw new Error('fixture contract')
    const value = paragraph.inlines[1]
    if (value?.type !== 'evidence_value') throw new Error('fixture contract')
    value.evidence_id = 'ev_missing'

    expect(() => render(<AttributedAnswerRenderer answer={invalid} />)).toThrow(ProtocolViolation)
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
      { type: 'proposal_ref', block_id: 'b_proposal', group_id: 'group_1' }
    )

    render(
      <AttributedAnswerRenderer
        answer={complete}
        artifacts={[
          {
            artifact_id: 'artifact_1',
            kind: 'text',
            title: 'Liquidity note',
            mime_type: 'text/plain',
            data: 'Keep the reserve accessible.',
            source_ids: [],
            metadata: {},
          },
        ]}
        renderProposalRef={(groupId) =>
          groupId === 'group_1' ? <div>Approve reserve transfer</div> : null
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
    expect(document.querySelector('.katex')).not.toBeNull()
    expect(document.querySelector('hr')).not.toBeNull()
  })
})
