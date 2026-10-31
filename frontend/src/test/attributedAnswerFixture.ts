import type { AttributedAnswer } from '@vestry/runtime-contracts'

const HASH = 'a'.repeat(64)

export const attributedAnswerFixture = (
  text = 'A typed answer.',
  options: { runId?: string; sessionId?: string } = {}
): AttributedAnswer => {
  const runId = options.runId ?? 'run-typed'
  const sessionId = options.sessionId ?? 'session-typed'
  return {
    document: {
      schema_version: 2,
      document_id: 'doc_run-typed',
      revision: 1,
      visibility: 'user',
      blocks: [
        {
          type: 'paragraph',
          block_id: 'block_1',
          inlines: [{ type: 'text', node_id: 'node_1', text, marks: [] }],
        },
      ],
      plain_text: text,
      digest: HASH,
    },
    attribution: {
      schema_version: 4,
      graph_id: 'graph_run-typed',
      run_id: runId,
      session_id: sessionId,
      document_id: 'doc_run-typed',
      revision: 1,
      sources: [],
      evidence: [],
      evidence_spans: [],
      claims: [],
      answer_spans: [],
      sentence_spans: [],
      citation_groups: [],
      edges: [],
      assessments: [],
      formulas: [],
      issues: [],
      metrics: [],
      graph_hash: HASH,
    },
  }
}
