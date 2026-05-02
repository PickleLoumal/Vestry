import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { StructuredDocumentRenderer } from './StructuredDocumentRenderer'

const buildFact = (
  overrides: Partial<{
    id: string
    label: string
    display_value: string
    source: 'quant' | 'calc' | 'scout'
    kind: 'metric' | 'price' | 'ratio' | 'cashflow' | 'simulation' | 'derived'
    query_timestamp: string
    fact_scope: 'user_financial' | 'external_market' | 'derived'
  }> = {}
) => ({
  id: 'fact_0001',
  source: 'quant' as const,
  kind: 'metric' as const,
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-23T00:00:00Z',
  fact_scope: 'user_financial' as const,
  ...overrides,
})

describe('StructuredDocumentRenderer', () => {
  it('renders one assembled markdown document with headings, lists, bold text, and fact spans', () => {
    const handleSelect = vi.fn()

    render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: '## Summary\n\n- Runway is **' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: '** after this purchase.' },
        ]}
        facts={[buildFact()]}
        onFactSelect={handleSelect}
      />
    )

    expect(screen.getByRole('heading', { name: 'Summary' })).toBeInTheDocument()
    expect(screen.getByText(/Runway is/, { selector: 'li' })).toBeInTheDocument()

    const factButton = screen.getByRole('button', { name: 'USD 100' })
    expect(factButton).toBeInTheDocument()

    fireEvent.click(factButton)

    expect(handleSelect).toHaveBeenCalledWith('fact_0001')
    expect(screen.getByText(/after this purchase\./)).toBeInTheDocument()
  })

  it('replaces fact placeholders inside table cells and preserves surrounding text', () => {
    render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: '| Metric | Value |\n| - | - |\n| Cash runway | ' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: ' |\n| Debt ratio | ' },
          { type: 'ref', fact_id: 'fact_0002' },
          { type: 'text', text: ' |' },
        ]}
        facts={[
          buildFact(),
          buildFact({
            id: 'fact_0002',
            label: 'Debt ratio',
            display_value: '14%',
            source: 'calc',
            kind: 'ratio',
          }),
        ]}
      />
    )

    expect(screen.getByText('Cash runway')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'USD 100' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '14%' })).toBeInTheDocument()
  })

  it('hides citation brackets wrapping a resolved FACT token (`[ … ]`), keeping inner FactSpan only', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: 'Momentum is broadly negative at [' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: '] week over week.' },
        ]}
        facts={[buildFact({ display_value: '-9.3%' })]}
      />
    )

    const p = container.querySelector('p')
    expect(p).toBeTruthy()
    expect(p?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
      'Momentum is broadly negative at -9.3% week over week.'
    )
    expect(screen.getByRole('button', { name: '-9.3%' })).toBeInTheDocument()
  })

  it('does not strip `[` when it is not the opening bracket glued before the FACT token', () => {
    render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: 'Exposure [not closed ' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: 'yet.' },
        ]}
        facts={[buildFact({ display_value: '-9.3%' })]}
      />
    )

    expect(screen.getByText(/\[/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '-9.3%' })).toBeInTheDocument()
  })

  it('strips opening `[` when punctuation follows FACT (no trailing `]` after placeholder)', () => {
    const { container } = render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: '负 [' },
          { type: 'ref', fact_id: 'fact_0001' },
          { type: 'text', text: ' , list continues.' },
        ]}
        facts={[buildFact({ display_value: '-9.3%' })]}
      />
    )

    const p = container.querySelector('p')
    expect(p?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
      '负 -9.3% , list continues.'
    )
    expect(screen.getByRole('button', { name: '-9.3%' })).toBeInTheDocument()
  })

  it('shows a plain fallback marker when a fact placeholder has no matching fact row', () => {
    render(
      <StructuredDocumentRenderer
        parts={[
          { type: 'text', text: 'Missing evidence ' },
          { type: 'ref', fact_id: 'fact_missing' },
          { type: 'text', text: ' should stay visible.' },
        ]}
        facts={[buildFact()]}
      />
    )

    expect(screen.getByText('[fact_missing]')).toBeInTheDocument()
    expect(screen.getByText(/should stay visible\./)).toBeInTheDocument()
  })
})
