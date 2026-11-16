import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'

import { PluginMentionPill } from '../PluginMentionPill'

describe('PluginMentionPill', () => {
  it('keeps the visual @ hidden without an independent vertical offset', () => {
    const { container } = render(
      <MemoryRouter>
        <PluginMentionPill mention={{ type: 'plugin', id: 'goal', label_snapshot: 'Goal' }} />
      </MemoryRouter>
    )

    const mention = screen.getByRole('button', { name: 'Plugin Goal' })
    expect(mention).toHaveTextContent('Goal')
    expect(mention).not.toHaveTextContent('@Goal')
    expect(mention).toHaveClass('items-baseline', 'align-baseline')
    expect(mention.parentElement).toHaveClass('relative', 'inline')
    expect(mention.parentElement).not.toHaveClass('-top-px')
    expect(mention).toHaveStyle({ font: 'inherit' })
    expect(container.querySelector('img')?.parentElement).toHaveClass('size-4')
  })
})
