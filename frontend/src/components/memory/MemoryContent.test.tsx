import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { MemoryContent } from './MemoryContent'

describe('Readable memory sources', () => {
  it('displays source messages and nested tool records without the JSONL transport fields', () => {
    const content = [
      {
        timestamp: '2026-09-24',
        payload: { type: 'message', role: 'user', content: [{ text: '我的目标是挪威旅行。' }] },
      },
      {
        payload: {
          type: 'function_call',
          name: 'ledger_transactions_query',
          call_id: 'internal-call',
        },
      },
      {
        payload: {
          type: 'function_call_output',
          output: JSON.stringify({
            summary_text: 'Transaction detail query completed.',
            matched_count: { value: '108', ref: 'v260' },
            scope: {
              start_date: '2026-08-01',
              end_date: '2026-09-24',
              query_fingerprint: 'internal-fingerprint',
            },
            items: [
              {
                transaction_id: 'internal-uuid',
                record: {
                  fields: [
                    { label: 'Date', value: '2026-08-25', ref: 'v1' },
                    { label: 'Description', value: 'Contribution to 挪威极光之旅' },
                    { label: 'Amount', value: 'HKD 1,000.00', formula_ref: 'v2' },
                  ],
                },
              },
            ],
            pagination: { has_more: true },
          }),
        },
      },
    ]
      .map((record) => JSON.stringify(record))
      .join('\n')
    const { container } = render(<MemoryContent content={content} path="sessions/source.jsonl" />)
    expect(screen.getByText('我的目标是挪威旅行。')).toBeInTheDocument()
    expect(screen.getByRole('table')).toHaveTextContent('HKD 1,000.00')
    expect(container).toHaveTextContent('Matching transactions: 108')
    expect(container).toHaveTextContent('one page of results')
    expect(container).not.toHaveTextContent(/internal-|formula_ref|timestamp|function_call/)
  })
  it('renders wiki prose and topic links while hiding its storage front matter', () => {
    const content =
      '---\n{"title":"Aurora trip","sources":[],"aliases":[]}\n---\n# Aurora trip\n\nPlan with [[people/kiona|Kiona]].'
    const { container } = render(<MemoryContent content={content} path="knowledge/goals/trip.md" />)
    expect(screen.getByRole('heading', { name: 'Aurora trip' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Kiona' })).toHaveAttribute(
      'href',
      '/memory?topic=people%2Fkiona'
    )
    expect(container).not.toHaveTextContent('aliases')
  })
})
