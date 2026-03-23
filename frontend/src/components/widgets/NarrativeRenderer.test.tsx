import { fireEvent, render, screen } from '@testing-library/react'
import type { ComponentType } from 'react'
import { describe, expect, it, vi } from 'vitest'

import * as widgets from './index'

const buildFact = () => ({
  id: 'fact_0001',
  source: 'quant' as const,
  kind: 'metric' as const,
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-23T00:00:00Z',
  fact_scope: 'user_financial' as const,
})

const buildDocument = () => ({
  blocks: [
    {
      id: 'block_heading',
      type: 'heading' as const,
      parts: [{ kind: 'text', text: 'Runway update' }],
    },
    {
      id: 'block_paragraph',
      type: 'paragraph' as const,
      parts: [
        { kind: 'text', text: 'Your runway is ' },
        { kind: 'fact_ref', fact_id: 'fact_0001' },
        { kind: 'text', text: ' after this purchase.' },
      ],
    },
    {
      id: 'block_bullet',
      type: 'bullet_item' as const,
      parts: [
        { kind: 'text', text: 'Keep at least ' },
        { kind: 'fact_ref', fact_id: 'fact_0001' },
        { kind: 'text', text: ' in reserve.' },
      ],
    },
  ],
})

describe('Narrative widgets', () => {
  it('renders FactSpan using display_value and preserves fact_id', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan

    expect(FactSpan).toBeTypeOf('function')

    const handleSelect = vi.fn()

    render(<FactSpan fact={buildFact()} onSelect={handleSelect} />)

    const factButton = screen.getByRole('button', { name: 'USD 100' })
    expect(factButton).toHaveAttribute('data-fact-id', 'fact_0001')

    fireEvent.click(factButton)

    expect(handleSelect).toHaveBeenCalledWith('fact_0001')
  })

  it('renders structured narrative blocks and maps fact_ref parts to FactSpan', () => {
    const NarrativeRenderer = (
      widgets as { NarrativeRenderer?: ComponentType<Record<string, unknown>> }
    ).NarrativeRenderer

    expect(NarrativeRenderer).toBeTypeOf('function')

    const handleSelect = vi.fn()

    render(
      <NarrativeRenderer
        document={buildDocument()}
        facts={[buildFact()]}
        onFactSelect={handleSelect}
      />
    )

    expect(screen.getByRole('heading', { name: 'Runway update' })).toBeInTheDocument()
    expect(screen.getByText(/Your runway is/)).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'USD 100' })).toHaveLength(2)
    expect(screen.getByRole('listitem')).toHaveTextContent('Keep at least USD 100 in reserve.')

    fireEvent.click(screen.getAllByRole('button', { name: 'USD 100' })[0])

    expect(handleSelect).toHaveBeenCalledWith('fact_0001')
  })
})
