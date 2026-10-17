import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { MemoryMarkdownRenderer } from './MemoryMarkdownRenderer'

describe('Memory Markdown', () => {
  it('renders CommonMark and GFM documents with their semantic structure intact', () => {
    const { container } = render(
      <MemoryMarkdownRenderer>
        {[
          ...Array.from({ length: 6 }, (_, i) => `${'#'.repeat(i + 1)} Heading ${i + 1}\n`),
          '**Bold** and *emphasis* and ~~removed~~ with `inline code`.',
          '',
          '- Parent item\n  - Nested item\n\n3. Third item\n4. Fourth item',
          '',
          '- [x] Finished\n- [ ] Pending',
          '',
          '> Quoted paragraph',
          '',
          '---',
          '',
          '| Name | Value |\n| --- | ---: |\n| Balance | 100 |',
          '',
          '```typescript\nconst total = 100\n```',
          '',
          '[Documentation](https://example.com "Reference")',
          '',
          '![Diagram](/diagram.png)',
          '',
          'A footnote.[^note]\n\n[^note]: Supporting detail.',
        ].join('\n')}
      </MemoryMarkdownRenderer>
    )
    for (let level = 1; level <= 6; level++) {
      expect(screen.getByRole('heading', { level, name: `Heading ${level}` })).toBeInTheDocument()
    }
    expect(container.querySelector('ul ul')).toHaveTextContent('Nested item')
    expect(container.querySelector('ol[start="3"]')).toHaveTextContent('Third item')
    expect(screen.getByRole('checkbox', { checked: true })).toBeDisabled()
    expect(screen.getByRole('checkbox', { checked: false })).toBeDisabled()
    expect(container.querySelector('blockquote')).toHaveTextContent('Quoted paragraph')
    expect(screen.getByRole('separator')).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: '100' })).toHaveStyle({
      textAlign: 'right',
    })
    expect(container.querySelector('pre code.language-typescript')).toHaveTextContent(
      'const total = 100'
    )
    expect(container.querySelector('strong')).toHaveTextContent('Bold')
    expect(container.querySelector('em')).toHaveTextContent('emphasis')
    expect(container.querySelector('del')).toHaveTextContent('removed')
    expect(screen.getByRole('link', { name: 'Documentation' })).toHaveAttribute(
      'title',
      'Reference'
    )
    expect(screen.getByRole('img', { name: 'Diagram' })).toHaveAttribute('src', '/diagram.png')
    expect(container.querySelector('[data-footnotes]')).toHaveTextContent('Supporting detail.')
  })

  it('uses the answer dialect for inline and display math and escaped currency', () => {
    const { container } = render(
      <MemoryMarkdownRenderer>
        {'Cost is \\$20 and \\$30.\n\nInline $x^2$.\n\n$$\ny = x + 1\n$$'}
      </MemoryMarkdownRenderer>
    )
    expect(container).toHaveTextContent('Cost is $20 and $30.')
    expect(container.querySelectorAll('.katex')).toHaveLength(2)
    expect(container.querySelector('.katex-display')).not.toBeNull()
  })
})
