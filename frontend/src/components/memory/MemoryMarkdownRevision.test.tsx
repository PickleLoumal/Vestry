import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { MemoryTopicBody } from './MemoryTopicView'

afterEach(cleanup)

it('renders inline Chinese revisions within Markdown headings, lists and tables', () => {
  const before =
    '# 预算\n\n每月预算 **100 元**。\n\n- 早餐\n- 交通\n\n| 类别 | 金额 |\n| --- | --- |\n| 交通 | 20 |\n'
  const after =
    '# 预算\n\n每月预算 **150 元**。\n\n- 早餐\n- 出行\n\n| 类别 | 金额 |\n| --- | --- |\n| 交通 | 30 |\n'
  const { container } = render(
    <MemoryTopicBody
      page={{ body: after, sources: [] }}
      previousBody={before}
      pages={[]}
      onOpenTopic={vi.fn()}
      onOpenSource={vi.fn()}
    />
  )
  expect(screen.getByRole('heading', { name: '预算' })).toBeInTheDocument()
  expect(screen.getByRole('list')).toBeInTheDocument()
  expect(screen.getByRole('table')).toBeInTheDocument()
  expect(container.querySelector('strong del')).toHaveTextContent('0')
  expect(container.querySelector('strong ins')).toHaveTextContent('5')
  expect(container.querySelectorAll('del').length).toBeGreaterThan(1)
  expect(screen.getByRole('article')).not.toHaveTextContent('**')
})

it('shows deleted and added blocks, preserves code, and never renders raw HTML', () => {
  const before = '旧段落\n\n\x60\x60\x60js\nconst before = 1\n\x60\x60\x60'
  const after = '新段落\n\n<script>alert(1)</script>'
  const { container } = render(
    <MemoryTopicBody
      page={{ body: after, sources: [] }}
      previousBody={before}
      pages={[]}
      onOpenTopic={vi.fn()}
      onOpenSource={vi.fn()}
    />
  )
  expect(screen.getByRole('article')).toHaveTextContent('旧新段落')
  expect(container.querySelector('pre')).toHaveTextContent('const before = 1')
  expect(container.querySelector('script')).toBeNull()
})

it('keeps old citation mappings separate from new evidence', () => {
  const source = { path: 'notes/user/new.md', line_start: 1, line_end: 1, label: 'New source' }
  const open = vi.fn()
  render(
    <MemoryTopicBody
      page={{ body: 'Fact [cite:1]', sources: [source] }}
      previousBody="Fact [cite:1]"
      previousSources={[{ ...source, path: 'notes/user/old.md', label: 'Old source' }]}
      pages={[]}
      onOpenTopic={vi.fn()}
      onOpenSource={open}
    />
  )
  expect(screen.getByTitle('Old source')).toHaveTextContent('1')
  const oldCitation = screen.getByTitle('Old source')
  const currentCitation = screen.getByRole('button', { name: 'Open source 1' })
  for (const citation of [oldCitation, currentCitation]) {
    expect(citation).toHaveClass('mx-0.5', 'inline', 'text-xs', 'text-muted-foreground')
    expect(citation.querySelector('sup')).toHaveTextContent('1')
  }
  fireEvent.click(screen.getByRole('button', { name: 'Open source 1' }))
  expect(open).toHaveBeenCalledWith(source)
})

it('renders all removed content when a topic is deleted', () => {
  const { container } = render(
    <MemoryTopicBody
      page={{ body: '', sources: [] }}
      previousBody="Deleted paragraph"
      pages={[]}
      onOpenTopic={vi.fn()}
      onOpenSource={vi.fn()}
    />
  )
  expect(container.querySelector('.memory-revision-removed')).toHaveTextContent('Deleted paragraph')
})
