import { answerPresentation } from '@/components/widgets/answerPresentation'
import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { StreamingAgentMessage, splitStreamingMarkdown } from '../StreamingAgentMessage'

describe('StreamingAgentMessage', () => {
  afterEach(() => vi.useRealTimers())

  it('uses the canonical answer typography and GFM table geometry', () => {
    const { container } = render(
      <StreamingAgentMessage
        markdown={`## 收支趋势总览

| 指标 | 近 3 个月 | 近 6 个月 |
| --- | ---: | ---: |
| 月均收入 | HKD 32,338.66/月 | HKD 36,721.72/月 |
| 储蓄率 | 1.3% | 10.9% |`}
      />
    )

    const article = container.querySelector('[data-streaming-agent-message]')
    expect(article).toHaveClass(...answerPresentation.article.split(' '))
    expect(screen.getByRole('heading', { level: 2 })).toHaveClass(
      ...answerPresentation.heading2.split(' ')
    )
    expect(screen.getByRole('table')).toHaveClass(...answerPresentation.table.split(' '))
    expect(screen.getByRole('columnheader', { name: '指标' })).toHaveClass(
      ...answerPresentation.tableHeadCell.split(' ')
    )
    expect(screen.getByRole('cell', { name: '1.3%' })).toHaveClass(
      ...answerPresentation.tableBodyCell.split(' ')
    )
    expect(screen.getByRole('table').parentElement).toHaveClass('vestry-data-table-shell')
    expect(screen.getByRole('table').parentElement?.parentElement).toHaveClass(
      ...answerPresentation.tableViewport.split(' ')
    )
  })

  it('keeps completed blocks stable while only the unfinished tail changes', () => {
    expect(splitStreamingMarkdown('First paragraph.\n\nSecond paragraph')).toEqual({
      completed: ['First paragraph.'],
      pending: 'Second paragraph',
    })
  })

  it('does not split fenced code at internal blank lines', () => {
    expect(splitStreamingMarkdown('```ts\nconst first = 1\n\nconst second = 2')).toEqual({
      completed: [],
      pending: '```ts\nconst first = 1\n\nconst second = 2',
    })
  })

  it('uses parser boundaries for nested lists, long fences and document references', () => {
    const nested = '- Parent\n\n  continuation\n\n  - Nested'
    expect(splitStreamingMarkdown(nested)).toEqual({ completed: [], pending: nested })
    const fence = '````js\n```\n\ninside\n````'
    expect(splitStreamingMarkdown(fence)).toEqual({ completed: [], pending: fence })
    const reference = '[Guide][docs]\n\n[docs]: https://example.com'
    expect(splitStreamingMarkdown(reference)).toEqual({ completed: [], pending: reference })
  })

  it('paces a provider burst instead of painting the entire appended answer in one frame', async () => {
    vi.useFakeTimers()
    const suffix = '这是一段由供应商一次性突发返回、需要逐步呈现的最终回答。'.repeat(24)
    const { container, rerender } = render(<StreamingAgentMessage markdown="开头：" />)

    rerender(<StreamingAgentMessage markdown={`开头：${suffix}`} />)

    const streamedArticle = () => container.querySelector('[data-streaming-agent-message]')
    expect(streamedArticle()).not.toHaveTextContent(`开头：${suffix}`)

    act(() => {
      vi.advanceTimersByTime(16)
    })
    const partiallyRevealed = streamedArticle()?.textContent ?? ''
    expect(partiallyRevealed.length).toBeGreaterThan('开头：'.length)
    expect(partiallyRevealed.length).toBeLessThan(`开头：${suffix}`.length)

    for (let frame = 0; frame < 120; frame += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(16)
      })
    }
    expect(streamedArticle()).toHaveTextContent(`开头：${suffix}`)
  })
})
