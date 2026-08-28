import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'

import { PluginMentionPill } from '../PluginMentionPill'

describe('PluginMentionPill', () => {
  it('keeps the visual @ hidden and nudges the compact mention into line with body text', () => {
    const { container } = render(
      <MemoryRouter>
        <PluginMentionPill mention={{ type: 'plugin', id: 'goal', label_snapshot: 'Goal' }} />
      </MemoryRouter>
    )

    const mention = screen.getByRole('button', { name: 'Plugin Goal' })
    expect(mention).toHaveTextContent('Goal')
    expect(mention).not.toHaveTextContent('@Goal')
    expect(mention).toHaveClass('h-5', 'align-middle')
    expect(mention.parentElement).toHaveClass('-top-px', 'align-middle')
    expect(mention).toHaveStyle({ font: 'inherit' })
    expect(container.querySelector('img')).toHaveClass('size-4')
  })
})
